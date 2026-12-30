"""Sync between the primary core (server) and the secondary core (device).

This is the heart of the dual-core design: the *same* ``SingularityCore``
runs in two places — once as the authoritative **primary** (server) and once
as a self-sufficient **secondary** (on the phone). Each side keeps working
fully offline; when a connection is available they reconcile:

  - the secondary **pushes** the experiences it learned locally,
  - the primary **pulls** the authoritative state down to the device,
  - conflicts resolve to the primary (source of truth).

Sync is **idempotent**: every record carries a stable id, and re-running a
sync never duplicates data, so it is safe to call as often as desired.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from memory_store import MemoryStore
from singularity_core import SingularityCore


@dataclass
class SyncReport:
    """Outcome of one sync pass."""

    pushed_memories: int = 0
    pushed_corrections: int = 0
    pulled_memories: int = 0
    pulled_corrections: int = 0
    pulled_skills: int = 0
    conflicts: int = 0
    synced_at: float = 0.0
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pushed_memories": self.pushed_memories,
            "pushed_corrections": self.pushed_corrections,
            "pulled_memories": self.pulled_memories,
            "pulled_corrections": self.pulled_corrections,
            "pulled_skills": self.pulled_skills,
            "conflicts": self.conflicts,
            "synced_at": self.synced_at,
            "notes": self.notes,
        }


class SyncManager:
    """Reconciles a secondary core with a primary core.

    Parameters
    ----------
    primary:
        The authoritative core (server). Always wins conflicts.
    secondary:
        The device-side core. Learns locally, pushes new experiences.
    """

    def __init__(self, primary: SingularityCore, secondary: SingularityCore) -> None:
        self.primary = primary
        self.secondary = secondary

    # ------------------------------------------------------------------ #
    # Full reconciliation
    # ------------------------------------------------------------------ #
    def sync(self) -> SyncReport:
        """Push local device state up, pull authoritative state down."""
        report = SyncReport()

        # 1. Device -> Server: push memories the server has not seen.
        for entry in self.secondary.memory.recent(limit=10_000):
            if not self.primary.memory.has_memory(entry["id"]):
                self.primary.memory.add_with_id(
                    entry["id"],
                    entry["text"],
                    kind=entry.get("kind", "observation"),
                    source=entry.get("source", "device"),
                    tags=entry.get("tags", []),
                    metadata={**entry.get("metadata", {}), "synced_from": "device"},
                    created_at=entry.get("created_at"),
                )
                report.pushed_memories += 1

        # 2. Device -> Server: push corrections the server has not seen.
        for correction in self.secondary.memory.corrections(limit=10_000):
            if not self.primary.memory.has_correction(correction["id"]):
                self.primary.memory.record_correction_with_id(
                    correction["id"],
                    correction["original"],
                    correction["corrected"],
                    correction.get("reason", ""),
                )
                report.pushed_corrections += 1

        # 3. Server -> Device: pull authoritative memories the device lacks.
        for entry in self.primary.memory.recent(limit=10_000):
            if not self.secondary.memory.has_memory(entry["id"]):
                self.secondary.memory.add_with_id(
                    entry["id"],
                    entry["text"],
                    kind=entry.get("kind", "observation"),
                    source=entry.get("source", "server"),
                    tags=entry.get("tags", []),
                    metadata={**entry.get("metadata", {}), "synced_from": "server"},
                    created_at=entry.get("created_at"),
                )
                report.pulled_memories += 1

        # 4. Server -> Device: pull corrections the device lacks.
        for correction in self.primary.memory.corrections(limit=10_000):
            if not self.secondary.memory.has_correction(correction["id"]):
                self.secondary.memory.record_correction_with_id(
                    correction["id"],
                    correction["original"],
                    correction["corrected"],
                    correction.get("reason", ""),
                )
                report.pulled_corrections += 1

        # 5. Server -> Device: authoritative skills.
        for skill in self.primary.list_skills():
            existing_ids = {s.get("id") for s in self.secondary.list_skills()}
            if skill.get("id") and skill["id"] not in existing_ids:
                self.secondary._import_skill(skill)
                report.pulled_skills += 1

        report.synced_at = time.time()
        self._update_sync_state(report)
        return report

    # ------------------------------------------------------------------ #
    # Conflict resolution
    # ------------------------------------------------------------------ #
    def resolve_conflict(self, memory_id: str, server_text: str, device_text: str) -> str:
        """Resolve a conflicting memory by choosing the server's version.

        The primary is the source of truth. Returns the winning text and
        records the device's version as a correction so the disagreement is
        remembered.
        """
        report = self.primary.memory.add_with_id(
            memory_id,
            server_text,
            source="server",
            metadata={"resolved_conflict": True, "device_version": device_text},
        )
        self.primary.memory.record_correction(
            original=device_text,
            corrected=server_text,
            reason=f"conflict on {memory_id} resolved to primary",
        )
        return report.get("text", server_text)

    # ------------------------------------------------------------------ #
    # Sync bookkeeping
    # ------------------------------------------------------------------ #
    def _update_sync_state(self, report: SyncReport) -> None:
        """Persist the last sync summary so the core knows its sync state."""
        state_path = self.secondary.base_path / "sync_state.json"
        payload = {
            "last_sync": report.to_dict(),
            "device_id": self._device_id(),
            "primary_cycles": self.primary.state.cycles_run,
        }
        state_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _device_id(self) -> str:
        path = self.secondary.base_path / "device_id"
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        device_id = f"device-{int(time.time())}"
        path.write_text(device_id, encoding="utf-8")
        return device_id

    def sync_state(self) -> dict[str, Any]:
        """Return the secondary core's last sync summary, if any."""
        state_path = self.secondary.base_path / "sync_state.json"
        if not state_path.exists():
            return {"synced": False}
        payload = json.loads(state_path.read_text(encoding="utf-8"))
        payload["synced"] = True
        return payload

    # ------------------------------------------------------------------ #
    # Remote merge (device payload -> primary core)
    # ------------------------------------------------------------------ #
    @staticmethod
    def merge_payload(
        primary: SingularityCore, payload: dict[str, Any], device_id: str = "device"
    ) -> dict[str, Any]:
        """Merge a device's exported state into the primary core.

        Idempotent: only records the primary has not seen are added. Returns
        a summary of what was merged so the caller can reconcile.
        """
        memory = primary.memory
        merged_memories = 0
        merged_corrections = 0

        for entry in payload.get("memory", []):
            memory_id = entry.get("id")
            if not memory_id or memory.has_memory(memory_id):
                continue
            memory.add_with_id(
                memory_id,
                entry.get("text", ""),
                kind=entry.get("kind", "observation"),
                source=entry.get("source", device_id),
                tags=entry.get("tags", []),
                metadata={**entry.get("metadata", {}), "synced_from": device_id},
                created_at=entry.get("created_at"),
            )
            merged_memories += 1

        for correction in payload.get("corrections", []):
            correction_id = correction.get("id")
            if not correction_id or memory.has_correction(correction_id):
                continue
            memory.record_correction_with_id(
                correction_id,
                correction.get("original", ""),
                correction.get("corrected", ""),
                correction.get("reason", ""),
            )
            merged_corrections += 1

        # Skills learned on the device are accepted but the primary stays
        # authoritative; device skills are merged under the same id.
        for skill in payload.get("skills", []):
            skill_id = skill.get("id")
            if not skill_id:
                continue
            primary._import_skill(skill)

        return {
            "device_id": device_id,
            "merged_memories": merged_memories,
            "merged_corrections": merged_corrections,
            "device_skills": len(payload.get("skills", [])),
        }


def create_sync_manager(
    primary: SingularityCore, secondary: SingularityCore
) -> SyncManager:
    """Factory for a sync manager wired between two cores."""
    return SyncManager(primary, secondary)
