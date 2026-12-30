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


def test_register_and_heartbeat_device(isolated_base):
    core = _core(isolated_base)
    device = core.memory.register_device("dev-1", "هاتف أحمد", "android")
    assert device["device_id"] == "dev-1"
    assert device["status"] == "online"
    assert device["platform"] == "android"

    # Heartbeat refreshes last_seen.
    updated = core.memory.heartbeat("dev-1")
    assert updated["status"] == "online"
    assert updated["last_seen"] >= device["last_seen"]


def test_list_and_get_device(isolated_base):
    core = _core(isolated_base)
    core.memory.register_device("dev-1", "A")
    core.memory.register_device("dev-2", "B")
    assert len(core.memory.list_devices()) == 2
    assert core.memory.get_device("dev-1")["name"] == "A"
    assert core.memory.get_device("missing") is None


def test_device_registry_idempotent(isolated_base):
    core = _core(isolated_base)
    core.memory.register_device("dev-1", "first")
    core.memory.register_device("dev-1", "second")
    devices = core.memory.list_devices()
    assert len(devices) == 1
    assert devices[0]["name"] == "second"
