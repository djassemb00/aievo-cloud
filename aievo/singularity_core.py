"""The AI EVO core: a self-learning, evolving reasoning engine.

This is the heart of the system. It ties together:

  - a :class:`~storage.StorageBackend` (durable, searchable storage — local
    SQLite by default, or Supabase for central multi-device storage),
  - a :class:`~brain.SovereignBrain` (a small bilingual language model),

and adds the behaviour that makes it *learn and evolve*:

  * every reasoning cycle is recorded as a fact (memory grows),
  * repeated patterns are distilled into learnable **skills/rules**,
  * corrections are stored so mistakes are not repeated,
  * the core produces a **forecast** and tracks its own convergence,
  * the whole state can be **exported** so an Android client can reload it.

The core is deliberately synchronous and small so it behaves identically on a
phone (Termux) and in the cloud — and identically against SQLite or Supabase,
because it only ever talks to the storage abstraction.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from brain import SovereignBrain, get_brain
from commands import CommandStore
from config import get_base_path
from storage import StorageBackend, get_storage_backend


@dataclass
class CycleResult:
    """Outcome of one reasoning cycle."""

    cycle_id: str
    query: str
    response: str
    provider: str
    model: str
    sources: list[dict[str, Any]] = field(default_factory=list)
    skill_applied: str | None = None
    created_at: float = 0.0


@dataclass
class EvolutionState:
    """A lightweight self-description of how the core has evolved."""

    version: str = "1.0.0"
    cycles_run: int = 0
    skills_learned: int = 0
    corrections_recorded: int = 0
    last_forecast: str = ""
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "cycles_run": self.cycles_run,
            "skills_learned": self.skills_learned,
            "corrections_recorded": self.corrections_recorded,
            "last_forecast": self.last_forecast,
            "updated_at": self.updated_at,
        }


class SingularityCore:
    """The evolving AI core."""

    def __init__(
        self,
        base_path: Path | str | None = None,
        storage: StorageBackend | None = None,
        brain: SovereignBrain | None = None,
    ) -> None:
        self.base_path = Path(base_path) if base_path else get_base_path()
        self.base_path.mkdir(parents=True, exist_ok=True)
        # ``memory`` is exposed as an alias for the storage backend so the
        # rest of the code (and sync) can keep using ``core.memory``.
        self.storage = storage or get_storage_backend(base_path=self.base_path)
        self.memory = self.storage
        self.commands = CommandStore(self.storage)
        self.brain = brain or get_brain()
        self.state = self._load_state()

    # ------------------------------------------------------------------ #
    # State
    # ------------------------------------------------------------------ #
    def _load_state(self) -> EvolutionState:
        data = self.storage.load_state() or {}
        if not data:
            return EvolutionState()
        # Ensure every field has a value — missing keys or None values
        # (e.g. from an older state blob) fall back to the dataclass default.
        fields = EvolutionState.__dataclass_fields__
        clean = {k: (v if v is not None else fields[k].default) for k, v in
                 ((k, data.get(k)) for k in fields)}
        return EvolutionState(**clean)

    def _save_state(self) -> None:
        self.state.updated_at = time.time()
        self.storage.save_state(self.state.to_dict())

    # ------------------------------------------------------------------ #
    # Reasoning
    # ------------------------------------------------------------------ #
    def think(self, prompt: str, use_memory: bool = True) -> CycleResult:
        """Reason over a prompt, grounded in memory when requested."""
        context: list[str] = []
        sources: list[dict[str, Any]] = []
        skill = self._match_skill(prompt)

        if use_memory:
            recalled = self.memory.recall(prompt, limit=8)
            context = [r["text"] for r in recalled]
            sources = [{"id": r["id"], "text": r["text"], "kind": r["kind"]} for r in recalled]

        response = self.brain.think(prompt, context=context)

        # A correction entry in the prompt context is a strong signal to
        # explicitly avoid repeating that mistake.
        for correction in self.memory.corrections(limit=3):
            if correction["original"] and correction["original"] in prompt:
                response = self.brain.think(
                    f"تجنب تماماً هذا الخطأ السابق: {correction['original']}. "
                    f"التصحيح الصحيح هو: {correction['corrected']}.\n{prompt}",
                    context=context,
                )

        result = CycleResult(
            cycle_id=uuid.uuid4().hex[:12],
            query=prompt,
            response=response.text,
            provider=response.provider,
            model=response.model,
            sources=sources,
            skill_applied=skill,
            created_at=time.time(),
        )
        self._finish_cycle(result)
        return result

    def generate_forecast(self, horizon: int = 1) -> CycleResult:
        """Produce a forward-looking forecast based on current state."""
        summary = self._summarize()
        response = self.brain.generate_forecast(summary, horizon=horizon)
        result = CycleResult(
            cycle_id=uuid.uuid4().hex[:12],
            query="forecast",
            response=response.text,
            provider=response.provider,
            model=response.model,
            created_at=time.time(),
        )
        self.state.last_forecast = response.text
        self._finish_cycle(result)
        return result

    # ------------------------------------------------------------------ #
    # Learning
    # ------------------------------------------------------------------ #
    def _finish_cycle(self, result: CycleResult) -> None:
        """Record a cycle's outcome and evolve the core from it."""
        self.state.cycles_run += 1
        fact_text = f"[دورة {result.cycle_id}] سؤال: {result.query} ← جواب: {result.response[:200]}"
        memory_record = self.memory.record_cycle_fact(
            fact_text, tags=["cycle", result.provider]
        )
        self._learn_skills_from(memory_record["id"], result.query, result.response)
        self._save_state()

    def _learn_skills_from(self, memory_id: str, query: str, response: str) -> None:
        """Distill a repeated pattern into a durable skill/rule.

        Heuristic (model-free so it works under simulation): if the same query
        or intent appears more than ``SKILL_THRESHOLD`` times, freeze a reusable
        rule so future answers can cite it.
        """
        occurrences = self.memory.search(query, limit=20, kind="cycle_fact")
        if len(occurrences) >= self.SKILL_THRESHOLD:
            self._save_skill(query, response)

    # ------------------------------------------------------------------ #
    # Skills / rules
    # ------------------------------------------------------------------ #
    SKILL_THRESHOLD = 3

    def _save_skill(self, trigger: str, response: str) -> dict[str, Any]:
        skill = self.storage.save_skill(trigger, response)
        self.state.skills_learned = len(self.storage.list_skills())
        return skill

    def _import_skill(self, skill: dict[str, Any]) -> dict[str, Any]:
        """Import a skill from a peer, preserving its stable id (idempotent)."""
        return self.storage.import_skill(skill)

    def _load_skills(self) -> list[dict[str, Any]]:
        return self.storage.list_skills()

    def _match_skill(self, prompt: str) -> str | None:
        """Return a learned skill's id if its trigger appears in the prompt."""
        prompt_norm = " ".join(prompt.split())
        for skill in self._load_skills():
            trigger_norm = " ".join(skill.get("trigger", "").split())
            if trigger_norm and trigger_norm in prompt_norm:
                return skill.get("id")
        return None

    def list_skills(self) -> list[dict[str, Any]]:
        return self._load_skills()

    # ------------------------------------------------------------------ #
    # Feedback / evolution
    # ------------------------------------------------------------------ #
    def correct(self, original: str, corrected: str, reason: str = "") -> dict[str, Any]:
        """Record a correction so the core evolves away from a mistake."""
        correction = self.memory.record_correction(original, corrected, reason)
        self.state.corrections_recorded += 1
        self._save_state()
        return correction

    def _summarize(self) -> str:
        """A compact self-summary used for forecasting and export."""
        stats = self.memory.stats()
        recent = self.memory.recent(limit=5)
        parts = [
            f"عدد الدورات: {self.state.cycles_run}",
            f"عدد الذاكرة: {stats['entries']}",
            f"المهارات المتعلمة: {self.state.skills_learned}",
            f"التصحيحات: {self.state.corrections_recorded}",
        ]
        if recent:
            parts.append("آخر المدخلات: " + " | ".join(r["text"][:60] for r in recent))
        return "، ".join(parts)

    def status(self) -> dict[str, Any]:
        """A snapshot of the core's current state."""
        return {
            "brain_provider": self.brain.provider,
            "brain_model": self.brain.model,
            "convergence_factor": min(100, round(self.state.cycles_run * 3)),
            "evolution": self.state.to_dict(),
            "memory": self.memory.stats(),
            "skills": len(self._load_skills()),
        }

    # ------------------------------------------------------------------ #
    # Export / import (for the Android client)
    # ------------------------------------------------------------------ #
    def export_state(self) -> dict[str, Any]:
        """Export a portable snapshot of memory, skills and evolution state."""
        return {
            "version": self.state.version,
            "evolution": self.state.to_dict(),
            "memory": self.memory.recent(limit=100),
            "corrections": self.memory.corrections(limit=50),
            "skills": self._load_skills(),
            "exported_at": time.time(),
        }

    def import_state(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Import a snapshot produced by :meth:`export_state`."""
        added = 0
        for entry in payload.get("memory", []):
            self.memory.add(
                entry.get("text", ""),
                kind=entry.get("kind", "observation"),
                source=entry.get("source", "import"),
                tags=entry.get("tags", []),
                metadata=entry.get("metadata", {}),
            )
            added += 1
        for correction in payload.get("corrections", []):
            self.memory.record_correction(
                correction.get("original", ""),
                correction.get("corrected", ""),
                correction.get("reason", ""),
            )
        skills = payload.get("skills", [])
        for skill in skills:
            self.storage.import_skill(skill)
        self._save_state()
        return {"imported_memories": added, "imported_skills": len(skills)}


def create_core(base_path: Path | str | None = None) -> SingularityCore:
    """Factory for a fully-wired core."""
    return SingularityCore(base_path=base_path)
