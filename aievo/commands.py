"""Command system: the server issues commands, devices poll and acknowledge.

This is what enables "auto-update on command". The server queues a command
for a device; the device polls for pending commands, executes them
(e.g. pull a new state, run a sync, install an update), and acknowledges the
result. Commands flow through the storage backend, so they work on SQLite
(local) and Supabase (central) identically.

Typical command types:
  - ``SYNC``        : run a state sync with the primary.
  - ``PULL_STATE``  : download the authoritative state.
  - ``UPDATE``      : a content/logic update the device should apply.
  - ``NEW_TASK``    : a reasoning task the device should run.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from storage import StorageBackend

COMMAND_TYPES = ("SYNC", "PULL_STATE", "UPDATE", "NEW_TASK", "CUSTOM")


@dataclass
class CommandResult:
    """Outcome of issuing/acknowledging a command."""

    command: dict[str, Any]
    acknowledged: dict[str, Any] | None = None


class CommandStore:
    """A thin facade over the storage backend's command queue."""

    def __init__(self, storage: StorageBackend) -> None:
        self.storage = storage

    # ------------------------------------------------------------------ #
    # Server side
    # ------------------------------------------------------------------ #
    def issue(self, device_id: str, type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Queue a command for a device."""
        if type not in COMMAND_TYPES:
            type = "CUSTOM"
        return self.storage.issue_command(device_id, type, payload)

    def issue_sync(self, device_id: str) -> dict[str, Any]:
        """Issue a sync command — the device reconciles with the primary."""
        return self.issue(device_id, "SYNC", {"action": "sync"})

    def issue_update(self, device_id: str, version: str, content: dict[str, Any]) -> dict[str, Any]:
        """Issue a content/logic update the device should apply."""
        return self.issue(device_id, "UPDATE", {"version": version, "content": content})

    def list(self, limit: int = 20, status: str | None = None) -> list[dict[str, Any]]:
        """List commands (server-side view)."""
        return self.storage.list_commands(limit=limit, status=status)

    # ------------------------------------------------------------------ #
    # Device side
    # ------------------------------------------------------------------ #
    def poll(self, device_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return pending commands for a device."""
        return self.storage.poll_commands(device_id, limit=limit)

    def acknowledge(self, command_id: str, status: str = "executed", result: str = "") -> dict[str, Any] | None:
        """Confirm a command was executed."""
        return self.storage.acknowledge_command(command_id, status=status, result=result)

    def execute_and_ack(self, command: dict[str, Any], result: str = "") -> dict[str, Any] | None:
        """Acknowledge a command after the device handled it."""
        return self.acknowledge(command["id"], status="executed", result=result)


def get_command_store(storage: StorageBackend) -> CommandStore:
    """Factory for a command store."""
    return CommandStore(storage)
