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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.getenv("AIEVO_HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
    )
