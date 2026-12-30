"""Tests for the storage abstraction and cloud backup."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backup import BackupManager
from storage import SupabaseBackend, get_storage_backend


# ---------------------------------------------------------------------------
# Local / SQLite backend
# ---------------------------------------------------------------------------
def test_sqlite_backend_roundtrip(isolated_base):
    backend = get_storage_backend(provider="sqlite", base_path=isolated_base)
    backend.add("حقيقة محلية", kind="observation", tags=["test"])
    backend.record_correction("خطأ", "صحيح")

    stats = backend.stats()
    assert stats["entries"] == 1
    assert backend.recent(limit=5)[0]["text"] == "حقيقة محلية"
    assert backend.corrections()[0]["corrected"] == "صحيح"
    backend.close()


def test_get_storage_backend_defaults_to_sqlite(isolated_base):
    backend = get_storage_backend(base_path=isolated_base)
    assert backend.__class__.__name__ == "SqliteBackend"
    backend.close()


# ---------------------------------------------------------------------------
# Supabase backend against a mock PostgREST server
# ---------------------------------------------------------------------------
class _PostgRESTHandler(BaseHTTPRequestHandler):
    """A tiny in-memory PostgREST mock for testing."""

    memories: dict[str, dict] = {}
    corrections: dict[str, dict] = {}

    def log_message(self, *args):  # silence
        pass

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if path.endswith("evo_memories"):
            _PostgRESTHandler.memories[body["id"]] = body
            self._send(201, [body])
        elif path.endswith("evo_corrections"):
            _PostgRESTHandler.corrections[body["id"]] = body
            self._send(201, [body])
        elif path.endswith("evo_state"):
            self._send(201, [body])
        else:
            self._send(404, [])

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.endswith("evo_memories"):
            rows = list(_PostgRESTHandler.memories.values())
            rows.sort(key=lambda r: r.get("created_at", 0), reverse=True)
            self._send(200, rows)
        elif path.endswith("evo_corrections"):
            rows = list(_PostgRESTHandler.corrections.values())
            self._send(200, rows)
        else:
            self._send(200, [])


@pytest.fixture()
def supabase_server():
    _PostgRESTHandler.memories = {}
    _PostgRESTHandler.corrections = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), _PostgRESTHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def test_supabase_backend_add_and_recall(supabase_server):
    backend = SupabaseBackend(base_url=supabase_server, api_key="test-key")
    backend.add("ذكرى سحابية", kind="cycle_fact")
    backend.add("cloud memory note", kind="observation")

    assert backend.stats()["entries"] == 2
    recalled = backend.recall("ذكرى", limit=5)
    assert recalled, "should recall the Arabic memory"
    backend.close()


def test_supabase_backend_is_idempotent_with_ids(supabase_server):
    backend = SupabaseBackend(base_url=supabase_server, api_key="test-key")
    backend.add_with_id("dup-1", "نص مكرر")
    again = backend.add_with_id("dup-1", "نص مكرر")
    assert again["id"] == "dup-1"
    assert backend.stats()["entries"] == 1
    backend.close()


def test_supabase_backend_corrections(supabase_server):
    backend = SupabaseBackend(base_url=supabase_server, api_key="test-key")
    backend.record_correction("خطأ", "صحيح", reason="سبب")
    assert backend.corrections()[0]["corrected"] == "صحيح"
    backend.close()


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------
def test_local_backup_writes_file(tmp_path):
    manager = BackupManager(provider="local", backup_dir=tmp_path / "backups")
    result = manager.backup({"memory": [{"id": "1", "text": "x"}], "label": "test"}, label="state")
    assert result["provider"] == "local"
    assert (tmp_path / "backups" / result["path"].split("/")[-1]).exists()
    assert manager.latest_backup() is not None


def test_backup_missing_google_token(tmp_path, monkeypatch):
    monkeypatch.delenv("AIEVO_GOOGLE_TOKEN", raising=False)
    monkeypatch.delenv("GOOGLE_DRIVE_TOKEN", raising=False)
    manager = BackupManager(provider="google_drive", backup_dir=tmp_path)
    with pytest.raises(Exception):
        manager.backup({"memory": []})
