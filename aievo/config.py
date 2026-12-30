"""Configuration and path resolution for the AI EVO core.

All runtime state lives under a single base directory so the core can run
locally (a phone via Termux) or in a serverless/cloud environment where that
directory is a writable mount. Nothing is hardcoded to a specific machine.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

# Environment variable names. Centralised so the rest of the code never reads
# raw env vars inline.
ENV_BASE_PATH = "AIEVO_BASE_PATH"
ENV_DATA_DIR = "AIEVO_DATA_DIR"
ENV_LOG_DIR = "AIEVO_LOG_DIR"

# Default layout when no explicit env override is set.
_DEFAULT_SUBDIRS = ("memory", "logs", "skills", "models", "exports")


def get_base_path() -> Path:
    """Return the writable base directory for all AI EVO state.

    Priority:
      1. ``AIEVO_BASE_PATH`` env var
      2. ``AIEVO_DATA_DIR`` env var
      3. ``<repo>/aievo/runtime`` (relative to this file, so it is portable)
    """
    for key in (ENV_BASE_PATH, ENV_DATA_DIR):
        env_value = os.getenv(key)
        if env_value:
            return Path(env_value).expanduser().resolve()

    # Fall back to a sibling ``runtime`` directory inside the package folder.
    package_dir = Path(__file__).resolve().parent
    return (package_dir / "runtime").resolve()


def resolve_data_path(*parts: str) -> Path:
    """Resolve a path inside the base data directory, creating it if needed."""
    target = get_base_path().joinpath(*parts)
    target.mkdir(parents=True, exist_ok=True)
    return target


def memory_path() -> Path:
    """Directory holding the persistent memory database."""
    return resolve_data_path("memory")


def log_path() -> Path:
    """Directory holding runtime logs."""
    return resolve_data_path("logs")


def skills_path() -> Path:
    """Directory holding learned skills/rules exported by the core."""
    return resolve_data_path("skills")


def ensure_layout() -> Path:
    """Create the base directory and its standard sub-directories.

    Returns the base path. Safe to call on every start.
    """
    base = get_base_path()
    base.mkdir(parents=True, exist_ok=True)
    for sub in _DEFAULT_SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def prepare_runtime_base() -> Path:
    """Ensure a writable runtime base, seeding default state when needed.

    Designed for read-only serverless roots (e.g. Vercel ``/tmp``): the base
    directory is created and the standard layout is guaranteed, but nothing is
    ever written into the repository source tree.
    """
    ensure_layout()
    return get_base_path()


def seed_state_if_missing(state_dir: Path | None = None) -> Path:
    """Create any required seed files so the core starts from a clean state.

    This is intentionally minimal: the core is stateless until it is used, so
    no large seed blobs are shipped. Only directory structure is ensured.
    """
    base = state_dir or get_base_path()
    for sub in _DEFAULT_SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def describe() -> dict:
    """Return a snapshot of the resolved configuration for diagnostics."""
    base = get_base_path()
    return {
        "base_path": str(base),
        "memory_dir": str(memory_path()),
        "log_dir": str(log_path()),
        "skills_dir": str(skills_path()),
        "exists": base.exists(),
        "writable": os.access(base, os.W_OK) if base.exists() else False,
    }
