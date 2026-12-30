"""FastAPI server exposing the AI EVO core over HTTP.

This is the interface the Android client (and any other consumer) talks to.
It is intentionally small: the core does the real work, this module only
handles transport, optional auth, and JSON serialisation.

Run:
    python -m aievo.cloud_server        # or: uvicorn aievo.cloud_server:app
"""

from __future__ import annotations

import os

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from config import prepare_runtime_base
from singularity_core import create_core

app = FastAPI(
    title="AI EVO: Cloud Singularity Core",
    description="A self-learning, evolving AI core with persistent memory.",
    version="1.0.0",
)

# Wire the core once at startup. ``prepare_runtime_base`` guarantees a
# writable data directory on any host (phone Termux or serverless /tmp).
core = create_core(prepare_runtime_base())


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def require_api_token(x_aievo_token: str | None = Header(default=None)):
    """Optional shared-secret guard for state-changing endpoints.

    Only enforced when ``AIEVO_API_TOKEN`` is set; otherwise open (local dev).
    """
    expected = os.getenv("AIEVO_API_TOKEN")
    if expected and x_aievo_token != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing X-AIEVO-Token")


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class ThinkRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    use_memory: bool = True


class CorrectionRequest(BaseModel):
    original: str = Field(..., min_length=1)
    corrected: str = Field(..., min_length=1)
    reason: str = Field("", max_length=500)


class ImportRequest(BaseModel):
    payload: dict


class DeviceSyncRequest(BaseModel):
    """A device pushes its locally-learned state to the primary (server)."""

    device_id: str = Field("unknown", max_length=120)
    payload: dict  # An export produced by SingularityCore.export_state()


class ConflictRequest(BaseModel):
    memory_id: str = Field(..., min_length=1)
    server_text: str = Field(..., min_length=1)
    device_text: str = Field(..., min_length=1)


class CommandRequest(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=120)
    type: str = Field("SYNC", max_length=40)
    payload: dict = Field(default_factory=dict)


class AcknowledgeRequest(BaseModel):
    command_id: str = Field(..., min_length=1)
    status: str = Field("executed", max_length=40)
    result: str = Field("", max_length=2000)


class RegisterDeviceRequest(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=120)
    name: str = Field("", max_length=120)
    platform: str = Field("unknown", max_length=40)


# ---------------------------------------------------------------------------
# Read endpoints
# ---------------------------------------------------------------------------
@app.get("/")
def root():
    return {"service": "aievo-cloud", "status": "online", "version": app.version}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/status")
def status():
    """Full snapshot of the core's state."""
    return core.status()


@app.get("/brain")
def brain_info():
    """Which model/provider the core is currently using."""
    return {"provider": core.brain.provider, "model": core.brain.model}


@app.get("/memory")
def memory():
    """Memory stats and the most recent entries."""
    return {
        "stats": core.memory.stats(),
        "recent": core.memory.recent(limit=20),
    }


@app.get("/skills")
def skills():
    """Learned skills/rules."""
    return {"skills": core.list_skills(), "count": len(core.list_skills())}


# ---------------------------------------------------------------------------
# Action endpoints
# ---------------------------------------------------------------------------
@app.post("/think", dependencies=[Depends(require_api_token)])
def think(request: ThinkRequest):
    """Reason over a prompt, grounded in memory."""
    result = core.think(request.prompt, use_memory=request.use_memory)
    return {
        "cycle_id": result.cycle_id,
        "response": result.response,
        "provider": result.provider,
        "model": result.model,
        "sources": result.sources,
        "skill_applied": result.skill_applied,
        "grounded": bool(result.sources),
    }


@app.post("/forecast", dependencies=[Depends(require_api_token)])
def forecast(horizon: int = 1):
    """Generate a forward-looking forecast from current state."""
    result = core.generate_forecast(horizon=horizon)
    return {"cycle_id": result.cycle_id, "response": result.response,
            "provider": result.provider, "model": result.model}


@app.post("/correct", dependencies=[Depends(require_api_token)])
def correct(request: CorrectionRequest):
    """Record a correction — the core evolves away from this mistake."""
    return core.correct(request.original, request.corrected, request.reason)


@app.get("/export")
def export():
    """Export a portable state snapshot for the Android client."""
    return core.export_state()


@app.post("/import", dependencies=[Depends(require_api_token)])
def import_state(request: ImportRequest):
    """Import a state snapshot produced by /export."""
    return core.import_state(request.payload)


@app.get("/sync/state")
def sync_state():
    """Return the server's authoritative export for a device to pull."""
    return core.export_state()


@app.post("/sync/push", dependencies=[Depends(require_api_token)])
def sync_push(request: DeviceSyncRequest):
    """Merge a device's locally-learned state into the primary core.

    The server is the source of truth: device-originated memories and
    corrections are merged idempotently, then the authoritative state is
    returned so the device can reconcile in the same round-trip.
    """
    from sync import SyncManager

    # The primary core is ``core``; the device payload is merged in as a
    # transient secondary so the same idempotent logic is reused.
    device = core.export_state()  # current authoritative state
    result = SyncManager.merge_payload(core, request.payload, request.device_id)
    return {
        "device_id": request.device_id,
        "merged": result,
        "authoritative": device,
    }


@app.post("/sync/resolve", dependencies=[Depends(require_api_token)])
def sync_resolve(request: ConflictRequest):
    """Resolve a conflicting memory, keeping the server's version."""
    from sync import SyncManager

    manager = SyncManager(core, core)  # primary-only resolution
    winner = manager.resolve_conflict(
        request.memory_id, request.server_text, request.device_text
    )
    return {"memory_id": request.memory_id, "resolved_to": winner}


@app.get("/backup/provider")
def backup_provider():
    """Report which backup provider is configured."""
    from backup import get_backup_manager

    manager = get_backup_manager()
    return {"provider": manager.provider, "backup_dir": str(manager.backup_dir)}


@app.post("/backup", dependencies=[Depends(require_api_token)])
def run_backup():
    """Export the core state and upload it to the configured cloud backup."""
    from backup import get_backup_manager

    manager = get_backup_manager()
    payload = core.export_state()
    result = manager.backup(payload, label="server")
    return {"backup": result, "stats": core.memory.stats()}


@app.get("/backup/latest")
def latest_backup():
    """Return metadata about the most recent backup, if any."""
    from backup import get_backup_manager

    manager = get_backup_manager()
    return {"latest": manager.latest_backup()}


# ---------------------------------------------------------------------------
# Commands (server issues, device polls and acknowledges)
# ---------------------------------------------------------------------------
@app.post("/commands/issue", dependencies=[Depends(require_api_token)])
def issue_command(request: CommandRequest):
    """Queue a command for a device."""
    command = core.commands.issue(request.device_id, request.type, request.payload)
    return {"command": command}


@app.get("/commands")
def list_commands(status: str | None = None, limit: int = 20):
    """List commands (server-side view)."""
    return {"commands": core.commands.list(limit=limit, status=status)}


@app.get("/commands/poll")
def poll_commands(device_id: str, limit: int = 10):
    """A device polls for its pending commands."""
    return {"commands": core.commands.poll(device_id, limit=limit)}


@app.post("/commands/ack", dependencies=[Depends(require_api_token)])
def acknowledge_command(request: AcknowledgeRequest):
    """A device confirms a command was executed."""
    result = core.commands.acknowledge(request.command_id, request.status, request.result)
    if result is None:
        raise HTTPException(status_code=404, detail="Command not found")
    return {"acknowledged": result}


# ---------------------------------------------------------------------------
# Device registry
# ---------------------------------------------------------------------------
@app.post("/devices/register", dependencies=[Depends(require_api_token)])
def register_device(request: RegisterDeviceRequest):
    """Register a device (or refresh it)."""
    return core.memory.register_device(request.device_id, request.name, request.platform)


@app.post("/devices/heartbeat")
def device_heartbeat(device_id: str):
    """A device reports it is online."""
    device = core.memory.heartbeat(device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not registered")
    return device


@app.get("/devices")
def list_devices():
    """List all registered devices and their status."""
    return {"devices": core.memory.list_devices()}


@app.get("/devices/{device_id}")
def get_device(device_id: str):
    """Return a single device's record."""
    device = core.memory.get_device(device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.getenv("AIEVO_HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
    )
