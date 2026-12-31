"""Vercel entrypoint for the AI EVO cloud server.

Vercel loads the top-level ``app`` object from this module. Because the
AI EVO package lives in ``aievo/`` and its modules use flat imports
(``from config import ...``), this entrypoint puts ``aievo/`` on
``sys.path`` and re-exports the FastAPI application from
``aievo/cloud_server.py``.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "aievo"))

from cloud_server import app  # noqa: F401,E402
