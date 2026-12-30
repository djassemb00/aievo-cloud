"""Shared pytest fixtures.

Every test runs against a fresh temporary data directory so tests never touch
each other or the real runtime state.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Make the package importable when running tests from the repo root.
PACKAGE_DIR = Path(__file__).resolve().parent.parent
if str(PACKAGE_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGE_DIR))


@pytest.fixture()
def isolated_base(tmp_path, monkeypatch):
    """Point the core at a fresh temporary base directory."""
    base = tmp_path / "evo-runtime"
    monkeypatch.setenv("AIEVO_BASE_PATH", str(base))
    # Force simulation so no network/keys are needed.
    monkeypatch.setenv("AIEVO_AI_PROVIDER", "simulation")
    return base
