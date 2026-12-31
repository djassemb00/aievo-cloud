"""Storage abstraction for the AI EVO core.

The core must not care *where* its state lives. This module defines one
:class:`StorageBackend` interface and two implementations:

  - :class:`SqliteBackend`  — local, dependency-free (the default). Files on
    the phone or the server disk. Works immediately, no accounts.
  - :class:`SupabaseBackend` — a PostgreSQL-backed store reached over
    PostgREST. Central, queryable, the source of truth for a multi-device
    deployment.

Both implement exactly the same operations (a superset of
``MemoryStore``), so switching is a single environment variable
(``AIEVO_STORAGE``) and the core never changes.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from config import get_base_path

STORAGE_PROVIDERS = ("sqlite", "supabase")


# ---------------------------------------------------------------------------
# Backend interface (MemoryStore-compatible superset)
# ---------------------------------------------------------------------------
class StorageBackend(ABC):
    """The operations the core needs from a storage provider."""

    # -- memory -------------------------------------------------------- #
    @abstractmethod
    def add(self, text: str, kind: str = "observation", source: str = "user",
            tags: list[str] | None = None, metadata: dict[str, Any] | None = None) -> dict[str, Any]: ...

    @abstractmethod
    def add_with_id(self, memory_id: str, text: str, kind: str = "observation",
                    source: str = "user", tags: list[str] | None = None,
                    metadata: dict[str, Any] | None = None,
                    created_at: float | None = None) -> dict[str, Any]: ...

    @abstractmethod
    def has_memory(self, memory_id: str) -> bool: ...

    @abstractmethod
    def get(self, memory_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def recent(self, limit: int = 10, kind: str | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    def search(self, query: str, limit: int = 10, kind: str | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    def recall(self, query: str, limit: int = 8) -> list[dict[str, Any]]: ...

    @abstractmethod
    def stats(self) -> dict[str, Any]: ...

    @abstractmethod
    def record_cycle_fact(self, text: str, tags: list[str] | None = None) -> dict[str, Any]: ...

    @abstractmethod
    def record_correction(self, original: str, corrected: str, reason: str = "") -> dict[str, Any]: ...

    @abstractmethod
    def record_correction_with_id(self, correction_id: str, original: str, corrected: str, reason: str = "") -> dict[str, Any]: ...

    @abstractmethod
    def has_correction(self, correction_id: str) -> bool: ...

    @abstractmethod
    def corrections(self, limit: int = 10) -> list[dict[str, Any]]: ...

    # -- skills -------------------------------------------------------- #
    @abstractmethod
    def list_skills(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    def save_skill(self, trigger: str, response: str) -> dict[str, Any]: ...

    @abstractmethod
    def import_skill(self, skill: dict[str, Any]) -> dict[str, Any]: ...

    # -- state --------------------------------------------------------- #
    @abstractmethod
    def load_state(self) -> dict[str, Any]: ...

    @abstractmethod
    def save_state(self, state: dict[str, Any]) -> None: ...

    # -- commands -------------------------------------------------------- #
    @abstractmethod
    def issue_command(self, device_id: str, type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]: ...

    @abstractmethod
    def poll_commands(self, device_id: str, limit: int = 10) -> list[dict[str, Any]]: ...

    @abstractmethod
    def acknowledge_command(self, command_id: str, status: str = "executed", result: str = "") -> dict[str, Any] | None: ...

    @abstractmethod
    def list_commands(self, limit: int = 20, status: str | None = None) -> list[dict[str, Any]]: ...

    # -- device registry ------------------------------------------------- #
    @abstractmethod
    def register_device(self, device_id: str, name: str = "", platform: str = "unknown") -> dict[str, Any]: ...

    @abstractmethod
    def heartbeat(self, device_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def get_device(self, device_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def list_devices(self) -> list[dict[str, Any]]: ...

    # -- lifecycle ----------------------------------------------------- #
    @abstractmethod
    def clear(self) -> int: ...

    @abstractmethod
    def close(self) -> None: ...


# ---------------------------------------------------------------------------
# SQLite backend (local, default)
# ---------------------------------------------------------------------------
class SqliteBackend(StorageBackend):
    """Local storage backed by SQLite + FTS5 and small JSON files."""

    def __init__(self, base_path: Path | str | None = None) -> None:
        self.base_path = Path(base_path) if base_path else get_base_path()
        self.base_path.mkdir(parents=True, exist_ok=True)
        from memory_store import MemoryStore

        self.memory = MemoryStore(self.base_path / "memory" / "evo_memory.sqlite3")
        self._skills_index = self.base_path / "skills" / "skills.json"
        self._state_path = self.base_path / "sovereign_state.json"

    # memory ------------------------------------------------------------ #
    def add(self, text, kind="observation", source="user", tags=None, metadata=None):
        return self.memory.add(text, kind=kind, source=source, tags=tags, metadata=metadata)

    def add_with_id(self, memory_id, text, kind="observation", source="user", tags=None, metadata=None, created_at=None):
        return self.memory.add_with_id(memory_id, text, kind=kind, source=source,
                                       tags=tags, metadata=metadata, created_at=created_at)

    def has_memory(self, memory_id):
        return self.memory.has_memory(memory_id)

    def get(self, memory_id):
        return self.memory.get(memory_id)

    def recent(self, limit=10, kind=None):
        return self.memory.recent(limit=limit, kind=kind)

    def search(self, query, limit=10, kind=None):
        return self.memory.search(query, limit=limit, kind=kind)

    def recall(self, query, limit=8):
        return self.memory.search(query, limit=limit)

    def stats(self):
        return self.memory.stats()

    def record_cycle_fact(self, text, tags=None):
        return self.memory.record_cycle_fact(text, tags=tags)

    def record_correction(self, original, corrected, reason=""):
        return self.memory.record_correction(original, corrected, reason)

    def record_correction_with_id(self, correction_id, original, corrected, reason=""):
        return self.memory.record_correction_with_id(correction_id, original, corrected, reason)

    def has_correction(self, correction_id):
        return self.memory.has_correction(correction_id)

    def corrections(self, limit=10):
        return self.memory.corrections(limit=limit)

    # skills ------------------------------------------------------------ #
    def list_skills(self):
        if not self._skills_index.exists():
            return []
        try:
            return json.loads(self._skills_index.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []

    def save_skill(self, trigger, response):
        skills = self.list_skills()
        skills = [s for s in skills if s.get("trigger") != trigger]
        skill = {
            "id": uuid.uuid4().hex[:10],
            "trigger": trigger,
            "response": response,
            "learned_at": time.time(),
            "source": "evolved",
        }
        skills.append(skill)
        self._write_skills(skills)
        return skill

    def import_skill(self, skill):
        skills = self.list_skills()
        if skill.get("id") in {s.get("id") for s in skills}:
            return skill
        skills = [s for s in skills if s.get("trigger") != skill.get("trigger")]
        skills.append(skill)
        self._write_skills(skills)
        return skill

    def _write_skills(self, skills):
        self._skills_index.parent.mkdir(parents=True, exist_ok=True)
        self._skills_index.write_text(
            json.dumps(skills, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # state ------------------------------------------------------------- #
    def load_state(self):
        if not self._state_path.exists():
            return {}
        try:
            return json.loads(self._state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def save_state(self, state):
        self._state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # commands ---------------------------------------------------------- #
    def issue_command(self, device_id, type, payload=None):
        return self.memory.issue_command(device_id, type, payload)

    def poll_commands(self, device_id, limit=10):
        return self.memory.poll_commands(device_id, limit=limit)

    def acknowledge_command(self, command_id, status="executed", result=""):
        return self.memory.acknowledge_command(command_id, status=status, result=result)

    def list_commands(self, limit=20, status=None):
        return self.memory.list_commands(limit=limit, status=status)

    # device registry -------------------------------------------------- #
    def register_device(self, device_id, name="", platform="unknown"):
        return self.memory.register_device(device_id, name, platform)

    def heartbeat(self, device_id):
        return self.memory.heartbeat(device_id)

    def get_device(self, device_id):
        return self.memory.get_device(device_id)

    def list_devices(self):
        return self.memory.list_devices()

    # lifecycle -------------------------------------------------------- #
    def clear(self):
        return self.memory.clear()

    def close(self):
        self.memory.close()


# ---------------------------------------------------------------------------
# Supabase backend (PostgreSQL over PostgREST)
# ---------------------------------------------------------------------------
class SupabaseBackend(StorageBackend):
    """Central storage reached through Supabase's PostgREST API.

    Configured via environment variables:
      ``AIEVO_SUPABASE_URL`` / ``SUPABASE_URL``
      ``AIEVO_SUPABASE_KEY`` / ``SUPABASE_SERVICE_KEY``

    Tables (see ``supabase_schema.sql``): ``evo_memories``,
    ``evo_corrections``, ``evo_skills``, ``evo_state``.
    """

    def __init__(self, base_url: str | None = None, api_key: str | None = None) -> None:
        self.url = (base_url or os.getenv("AIEVO_SUPABASE_URL") or os.getenv("SUPABASE_URL")).rstrip("/")
        self.key = api_key or os.getenv("AIEVO_SUPABASE_KEY") or os.getenv("SUPABASE_SERVICE_KEY")
        if not self.url or not self.key:
            raise StorageError(
                "Supabase غير مضبوط: عيّن AIEVO_SUPABASE_URL و AIEVO_SUPABASE_KEY."
            )
        self._table = os.getenv("AIEVO_SUPABASE_TABLE", "evo_memories")
        self._corrections_table = "evo_corrections"
        self._skills_table = "evo_skills"
        self._state_table = "evo_state"

    # -- low-level HTTP ------------------------------------------------- #
    def _request(self, method: str, path: str, body: dict | None = None, on_conflict: str | None = None) -> Any:
        prefer = "return=representation"
        if on_conflict:
            prefer += ",resolution=merge-duplicates"
            path = path + f"?on_conflict={on_conflict}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{self.url}/rest/v1/{path}",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Prefer": prefer,
                "apikey": self.key,
                "Authorization": f"Bearer {self.key}",
            },
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else []
        except urllib.error.HTTPError as exc:
            raise StorageError(
                f"Supabase أعاد {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}"
            ) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise StorageError(f"تعذّر الوصول إلى Supabase: {exc}") from exc

    def _rows_to_memories(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for r in rows:
            out.append({
                "id": r.get("id"),
                "text": r.get("text", ""),
                "kind": r.get("kind", "observation"),
                "source": r.get("source", "user"),
                "tags": json.loads(r.get("tags") or "[]"),
                "created_at": r.get("created_at", 0),
                "metadata": json.loads(r.get("metadata") or "{}"),
            })
        return out

    # -- memory --------------------------------------------------------- #
    def add(self, text, kind="observation", source="user", tags=None, metadata=None):
        memory_id = uuid.uuid4().hex[:12]
        rows = self._request(
            "POST", self._table,
            {"id": memory_id, "text": text, "kind": kind, "source": source,
             "tags": json.dumps(tags or [], ensure_ascii=False),
             "metadata": json.dumps(metadata or {}, ensure_ascii=False),
             "created_at": time.time()},
        )
        return self._rows_to_memories(rows)[0] if rows else {"id": memory_id}

    def add_with_id(self, memory_id, text, kind="observation", source="user", tags=None, metadata=None, created_at=None):
        existing = self._request("GET", f"{self._table}?id=eq.{memory_id}&select=id")
        if existing:
            return self._rows_to_memories(existing)[0]
        ts = created_at if created_at is not None else time.time()
        rows = self._request(
            "POST", self._table,
            {"id": memory_id, "text": text, "kind": kind, "source": source,
             "tags": json.dumps(tags or [], ensure_ascii=False),
             "metadata": json.dumps(metadata or {}, ensure_ascii=False),
             "created_at": ts},
        )
        return self._rows_to_memories(rows)[0] if rows else {"id": memory_id}

    def has_memory(self, memory_id):
        rows = self._request("GET", f"{self._table}?id=eq.{memory_id}&select=id")
        return bool(rows)

    def get(self, memory_id):
        rows = self._request("GET", f"{self._table}?id=eq.{memory_id}")
        return self._rows_to_memories(rows)[0] if rows else None

    def recent(self, limit=10, kind=None):
        select = "id,text,kind,source,tags,created_at,metadata"
        if kind:
            path = f"{self._table}?select={select}&kind=eq.{kind}&order=created_at.desc&limit={limit}"
        else:
            path = f"{self._table}?select={select}&order=created_at.desc&limit={limit}"
        return self._rows_to_memories(self._request("GET", path))

    def search(self, query, limit=10, kind=None):
        # PostgREST has no FTS5; use ILIKE per token as a portable text filter.
        tokens = [t for t in query.replace('"', " ").split() if t]
        if not tokens:
            return self.recent(limit, kind)
        # Build ILIKE conditions with raw tokens; urlencode handles all encoding.
        conditions = [f"text=ilike.%{token}%" for token in tokens]
        select = "id,text,kind,source,tags,created_at,metadata"
        params = {
            "select": select,
            "or": "(" + ",".join(conditions) + ")",
            "order": "created_at.desc",
            "limit": str(limit),
        }
        if kind:
            params["kind"] = f"eq.{kind}"
        path = f"{self._table}?" + urllib.parse.urlencode(params, safe="(),%")
        return self._rows_to_memories(self._request("GET", path))

    def recall(self, query, limit=8):
        return self.search(query, limit=limit)

    def stats(self):
        count = self._request("GET", f"{self._table}?select=id")
        return {"entries": len(count), "backend": "supabase-postgrest", "url": self.url}

    def record_cycle_fact(self, text, tags=None):
        return self.add(text, kind="cycle_fact", source="core", tags=tags or ["cycle"])

    def record_correction(self, original, corrected, reason=""):
        correction_id = uuid.uuid4().hex[:12]
        rows = self._request(
            "POST", self._corrections_table,
            {"id": correction_id, "original": original, "corrected": corrected,
             "reason": reason, "created_at": time.time()},
        )
        return rows[0] if rows else {"id": correction_id}

    def record_correction_with_id(self, correction_id, original, corrected, reason=""):
        existing = self._request("GET", f"{self._corrections_table}?id=eq.{correction_id}&select=id")
        if existing:
            return existing[0]
        rows = self._request(
            "POST", self._corrections_table,
            {"id": correction_id, "original": original, "corrected": corrected,
             "reason": reason, "created_at": time.time()},
        )
        return rows[0] if rows else {"id": correction_id}

    def has_correction(self, correction_id):
        rows = self._request("GET", f"{self._corrections_table}?id=eq.{correction_id}&select=id")
        return bool(rows)

    def corrections(self, limit=10):
        return self._request(
            "GET",
            f"{self._corrections_table}?select=id,original,corrected,reason,created_at"
            f"&order=created_at.desc&limit={limit}",
        )

    # -- skills --------------------------------------------------------- #
    def list_skills(self):
        return self._request("GET", f"{self._skills_table}?select=id,trigger,response,learned_at,source")

    def save_skill(self, trigger, response):
        skill_id = uuid.uuid4().hex[:10]
        rows = self._request(
            "POST", self._skills_table,
            {"id": skill_id, "trigger": trigger, "response": response,
             "learned_at": time.time(), "source": "evolved"},
        )
        return rows[0] if rows else {"id": skill_id}

    def import_skill(self, skill):
        existing = self._request("GET", f"{self._skills_table}?id=eq.{skill.get('id')}&select=id")
        if existing:
            return skill
        self._request(
            "POST", self._skills_table,
            {"id": skill.get("id"), "trigger": skill.get("trigger", ""),
             "response": skill.get("response", ""),
             "learned_at": skill.get("learned_at", time.time()),
             "source": skill.get("source", "imported")},
        )
        return skill

    # -- state ---------------------------------------------------------- #
    def load_state(self):
        rows = self._request("GET", f"{self._state_table}?select=key,value")
        state = {}
        for row in rows:
            try:
                state[row["key"]] = json.loads(row["value"])
            except (json.JSONDecodeError, KeyError):
                state[row["key"]] = row.get("value")
        return state

    def save_state(self, state):
        self._request(
            "POST", self._state_table,
            {"key": "evo", "value": json.dumps(state, ensure_ascii=False)},
            on_conflict="key",
        )

    # -- commands -------------------------------------------------------- #
    def issue_command(self, device_id, type, payload=None):
        command_id = uuid.uuid4().hex[:12]
        rows = self._request(
            "POST", "evo_commands",
            {"id": command_id, "device_id": device_id, "type": type,
             "payload": json.dumps(payload or {}, ensure_ascii=False),
             "status": "pending", "result": "", "created_at": time.time()},
        )
        return rows[0] if rows else {"id": command_id, "device_id": device_id, "type": type, "status": "pending"}

    def poll_commands(self, device_id, limit=10):
        return self._request(
            "GET",
            f"evo_commands?select=id,device_id,type,payload,status,result,created_at,acknowledged_at"
            f"&device_id=eq.{device_id}&status=eq.pending&order=created_at.asc&limit={limit}",
        )

    def acknowledge_command(self, command_id, status="executed", result=""):
        # Supabase PATCH via POST with Prefer: return=representation is limited;
        # use an RPC-style upsert by replacing the row.
        rows = self._request(
            "GET", f"evo_commands?id=eq.{command_id}&select=id,device_id,type,payload,status,result,created_at,acknowledged_at"
        )
        if not rows:
            return None
        cmd = rows[0]
        cmd["status"] = status
        cmd["result"] = result
        cmd["acknowledged_at"] = time.time()
        self._request(
            "PATCH", f"evo_commands?id=eq.{command_id}",
            {"status": status, "result": result, "acknowledged_at": cmd["acknowledged_at"]},
        )
        return cmd

    def list_commands(self, limit=20, status=None):
        select = "id,device_id,type,payload,status,result,created_at,acknowledged_at"
        if status:
            return self._request("GET", f"evo_commands?select={select}&status=eq.{status}&order=created_at.desc&limit={limit}")
        return self._request("GET", f"evo_commands?select={select}&order=created_at.desc&limit={limit}")

    # -- device registry ------------------------------------------------ #
    def register_device(self, device_id, name="", platform="unknown"):
        rows = self._request(
            "POST", "evo_devices",
            {"device_id": device_id, "name": name, "platform": platform,
             "last_seen": time.time(), "registered_at": time.time(), "status": "online"},
            on_conflict="device_id",
        )
        return rows[0] if rows else {"device_id": device_id, "status": "online"}

    def heartbeat(self, device_id):
        rows = self._request(
            "GET", f"evo_devices?device_id=eq.{device_id}&select=device_id,name,platform,last_seen,registered_at,status"
        )
        if not rows:
            return None
        now = time.time()
        self._request("PATCH", f"evo_devices?device_id=eq.{device_id}",
                      {"last_seen": now, "status": "online"})
        rows[0]["last_seen"] = now
        rows[0]["status"] = "online"
        return rows[0]

    def get_device(self, device_id):
        rows = self._request(
            "GET", f"evo_devices?device_id=eq.{device_id}&select=device_id,name,platform,last_seen,registered_at,status"
        )
        return rows[0] if rows else None

    def list_devices(self):
        return self._request(
            "GET", "evo_devices?select=device_id,name,platform,last_seen,registered_at,status&order=last_seen.desc"
        )

    # -- lifecycle ------------------------------------------------------ #
    def clear(self):
        before = self.stats()["entries"]
        self._request("DELETE", self._table)
        return before

    def close(self):
        pass


class StorageError(RuntimeError):
    """Raised when a storage backend is misconfigured or unreachable."""


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------
def get_storage_backend(provider: str | None = None, base_path: Path | str | None = None) -> StorageBackend:
    """Return a storage backend selected by ``AIEVO_STORAGE``.

    Defaults to ``sqlite`` (local). When ``supabase`` is configured, the
    Supabase backend is used for central, multi-device storage.
    """
    chosen = (provider or os.getenv("AIEVO_STORAGE", "sqlite")).lower()
    if chosen not in STORAGE_PROVIDERS:
        chosen = "sqlite"
    if chosen == "supabase":
        return SupabaseBackend()
    return SqliteBackend(base_path)
