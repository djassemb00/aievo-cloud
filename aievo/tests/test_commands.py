"""Tests for the command system (server issues, device polls and acknowledges)."""

from __future__ import annotations

from commands import CommandStore
from singularity_core import SingularityCore


def _core(isolated_base) -> SingularityCore:
    return SingularityCore(base_path=isolated_base)


def test_issue_and_poll_command(isolated_base):
    core = _core(isolated_base)
    cmd = core.commands.issue("device-1", "SYNC", {"action": "sync"})
    assert cmd["status"] == "pending"
    assert cmd["device_id"] == "device-1"

    pending = core.commands.poll("device-1")
    assert len(pending) == 1
    assert pending[0]["id"] == cmd["id"]


def test_acknowledge_command(isolated_base):
    core = _core(isolated_base)
    cmd = core.commands.issue("device-1", "UPDATE", {"version": "2.0"})
    acked = core.commands.acknowledge(cmd["id"], status="executed", result="ok")
    assert acked["status"] == "executed"
    assert acked["acknowledged_at"] is not None

    # After acknowledgement, the device no longer sees it as pending.
    assert core.commands.poll("device-1") == []


def test_issue_sync_and_update_helpers(isolated_base):
    core = _core(isolated_base)
    sync_cmd = core.commands.issue_sync("device-1")
    assert sync_cmd["type"] == "SYNC"
    update_cmd = core.commands.issue_update("device-1", "1.2.0", {"content": "x"})
    assert update_cmd["type"] == "UPDATE"
    assert update_cmd["payload"]["version"] == "1.2.0"


def test_command_isolated_by_device(isolated_base):
    core = _core(isolated_base)
    core.commands.issue("device-A", "SYNC")
    core.commands.issue("device-B", "SYNC")
    assert len(core.commands.poll("device-A")) == 1
    assert len(core.commands.poll("device-B")) == 1
    # A third device sees nothing.
    assert core.commands.poll("device-C") == []


def test_list_commands_filters_by_status(isolated_base):
    core = _core(isolated_base)
    cmd = core.commands.issue("device-1", "SYNC")
    core.commands.acknowledge(cmd["id"], status="executed")

    pending = core.commands.list(status="pending")
    executed = core.commands.list(status="executed")
    assert pending == []
    assert len(executed) == 1


def test_command_store_over_backend(isolated_base):
    core = _core(isolated_base)
    store = CommandStore(core.storage)
    cmd = store.issue("dev-9", "CUSTOM", {"x": 1})
    assert store.acknowledge(cmd["id"], result="done")["result"] == "done"
