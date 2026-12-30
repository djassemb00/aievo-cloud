"""Tests for the dual-core sync between primary (server) and secondary (device)."""

from __future__ import annotations

from singularity_core import SingularityCore
from sync import SyncManager


def _cores(tmp_path, monkeypatch):
    server_base = tmp_path / "server"
    device_base = tmp_path / "device"
    monkeypatch.setenv("AIEVO_BASE_PATH", str(server_base))
    server = SingularityCore(base_path=server_base)
    device = SingularityCore(base_path=device_base)
    return server, device


def test_device_pushes_new_memories_to_server(tmp_path, monkeypatch):
    server, device = _cores(tmp_path, monkeypatch)
    # Device learns something locally while offline.
    device.memory.add("تعلم الجهاز أن العقدة 1 تحذف البيانات التالفة", kind="cycle_fact")
    device.memory.record_correction("خطأ محلي", "تصحيح محلي")

    manager = SyncManager(server, device)
    report = manager.sync()

    assert report.pushed_memories == 1
    assert report.pushed_corrections == 1
    assert server.memory.stats()["entries"] == 1
    assert any("تصحيح محلي" == c["corrected"] for c in server.memory.corrections())


def test_server_pulls_authoritative_state_to_device(tmp_path, monkeypatch):
    server, device = _cores(tmp_path, monkeypatch)
    # Server learns something authoritative.
    server.memory.add("القاعدة المعتمدة: افحص الصحة قبل التنفيذ", kind="cycle_fact")
    server._save_skill("فحص الصحة", "افحص الصحة أولاً")

    manager = SyncManager(server, device)
    report = manager.sync()

    assert report.pulled_memories == 1
    assert report.pulled_skills == 1
    assert device.memory.stats()["entries"] == 1
    assert device.list_skills(), "device should receive the authoritative skill"


def test_sync_is_idempotent(tmp_path, monkeypatch):
    server, device = _cores(tmp_path, monkeypatch)
    device.memory.add("حقيقة مكررة", kind="observation")

    manager = SyncManager(server, device)
    first = manager.sync()
    second = manager.sync()

    assert first.pushed_memories == 1
    # Second run finds nothing new.
    assert second.pushed_memories == 0
    assert second.pulled_memories == 0
    assert server.memory.stats()["entries"] == 1


def test_full_round_trip_bidirectional(tmp_path, monkeypatch):
    server, device = _cores(tmp_path, monkeypatch)
    # Both learn independently before connecting.
    server.memory.add("حكمة من الخادم", kind="cycle_fact")
    device.memory.add("خبرة من الجهاز", kind="cycle_fact")

    manager = SyncManager(server, device)
    report = manager.sync()

    # After sync both sides converge to the same state.
    assert server.memory.stats()["entries"] == 2
    assert device.memory.stats()["entries"] == 2
    assert report.pushed_memories == 1
    assert report.pulled_memories == 1


def test_conflict_resolution_prefers_server(tmp_path, monkeypatch):
    server, device = _cores(tmp_path, monkeypatch)
    # Same id, different content — a conflict.
    server.memory.add_with_id("m1", "النص المعتمد من الخادم")
    device.memory.add_with_id("m1", "النص المختلف من الجهاز")

    manager = SyncManager(server, device)
    # Push device version first (it will be skipped due to existing id).
    manager.sync()
    winner = manager.resolve_conflict("m1", "النص المعتمد من الخادم", "النص المختلف من الجهاز")

    assert winner == "النص المعتمد من الخادم"
    # The disagreement is remembered as a correction.
    assert server.memory.corrections()[0]["reason"].startswith("conflict on m1")


def test_merge_payload_is_idempotent(tmp_path, monkeypatch):
    server, device = _cores(tmp_path, monkeypatch)
    device.memory.add("معلومة من الجهاز", kind="observation")
    payload = device.export_state()

    from sync import SyncManager

    result1 = SyncManager.merge_payload(server, payload, device_id="dev-1")
    result2 = SyncManager.merge_payload(server, payload, device_id="dev-1")

    assert result1["merged_memories"] == 1
    assert result2["merged_memories"] == 0
    assert server.memory.stats()["entries"] == 1


def test_sync_state_persisted(tmp_path, monkeypatch):
    server, device = _cores(tmp_path, monkeypatch)
    manager = SyncManager(server, device)
    manager.sync()

    state = manager.sync_state()
    assert state["synced"] is True
    assert state["device_id"].startswith("device-")
