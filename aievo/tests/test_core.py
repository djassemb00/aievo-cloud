"""Tests for the AI EVO core: memory, reasoning, learning and evolution."""

from __future__ import annotations

import json

from memory_store import MemoryStore
from singularity_core import SingularityCore


def _core(isolated_base) -> SingularityCore:
    return SingularityCore(base_path=isolated_base)


def test_memory_add_and_recall(isolated_base):
    store = MemoryStore(isolated_base / "memory" / "test.sqlite3")
    store.add("تم تنفيذ دورة توسع للعقدة 1", kind="cycle_fact", tags=["expansion"])
    store.add("The core recorded a system event", kind="observation")

    found = store.search("دورة توسع", limit=5)
    assert len(found) >= 1
    assert "دورة توسع" in found[0]["text"]

    assert store.stats()["entries"] == 2
    store.close()


def test_core_think_grounded_in_memory(isolated_base):
    core = _core(isolated_base)
    # Seed memory so recall returns something.
    core.memory.add("العقدة الرئيسية تعمل بوضع المحاكاة", kind="cycle_fact")

    result = core.think("ما وضع العقدة الرئيسية؟", use_memory=True)
    assert result.response
    assert result.provider == "simulation"
    assert result.sources, "should recall at least one memory as a source"
    assert core.state.cycles_run == 1


def test_core_learns_skill_after_repeated_query(isolated_base):
    core = _core(isolated_base)
    # Repeat the same query enough times to trigger skill learning.
    for _ in range(SingularityCore.SKILL_THRESHOLD):
        core.think("ما هي حالة النظام؟")
    skills = core.list_skills()
    assert skills, "a skill should be distilled after repeated queries"
    assert skills[-1]["trigger"] == "ما هي حالة النظام؟"


def test_correction_records_and_counts(isolated_base):
    core = _core(isolated_base)
    before = core.state.corrections_recorded
    core.correct("إجابة خاطئة", "إجابة صحيحة", reason="تصحيح")
    assert core.state.corrections_recorded == before + 1
    corrections = core.memory.corrections()
    assert corrections[0]["corrected"] == "إجابة صحيحة"


def test_forecast_produces_response(isolated_base):
    core = _core(isolated_base)
    core.memory.add("وضع التشغيل الحالي", kind="observation")
    result = core.generate_forecast(horizon=2)
    assert result.response
    assert core.state.last_forecast == result.response


def test_export_import_roundtrip(isolated_base, tmp_path):
    core_a = _core(isolated_base)
    core_a.memory.add("حقيقة مهمة للنقل", kind="observation")
    core_a.correct("خطأ", "صحيح")
    payload = core_a.export_state()

    # Import into a fresh core in a different base dir.
    other_base = tmp_path / "other-runtime"
    core_b = SingularityCore(base_path=other_base)
    result = core_b.import_state(payload)
    assert result["imported_memories"] >= 1
    assert any("حقيقة مهمة للنقل" in m["text"] for m in core_b.memory.recent(limit=50))
    assert len(core_b.memory.corrections()) >= 1


def test_status_snapshot(isolated_base):
    core = _core(isolated_base)
    core.think("اختبار")
    status = core.status()
    assert status["brain_provider"] == "simulation"
    assert status["memory"]["backend"] == "sqlite-fts5"
    assert status["evolution"]["cycles_run"] == 1


def test_state_persists_across_restart(isolated_base):
    core_a = _core(isolated_base)
    core_a.think("دورة اختبار")
    cycles = core_a.state.cycles_run

    # Re-create the core from the same base — state should survive.
    core_b = SingularityCore(base_path=isolated_base)
    assert core_b.state.cycles_run == cycles
    state_file = isolated_base / "sovereign_state.json"
    assert state_file.exists()
    data = json.loads(state_file.read_text(encoding="utf-8"))
    assert data["cycles_run"] == cycles
