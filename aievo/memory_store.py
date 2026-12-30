"""Persistent memory for the AI EVO core.

Memory is the substrate of learning: every observation, fact, cycle outcome
and correction is stored here. Retrieval uses SQLite FTS5 full-text search,
which handles Arabic and English text directly, plus simple metadata filters.

The store is deliberately small and dependency-free (only the Python
``sqlite3`` module) so it runs identically on a phone and in the cloud.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from config import memory_path


def _now() -> float:
    return time.time()


class MemoryStore:
    """A durable store of experiences, facts and corrections."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            db_path = memory_path() / "evo_memory.sqlite3"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    # ------------------------------------------------------------------ #
    # Schema
    # ------------------------------------------------------------------ #
    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id          TEXT PRIMARY KEY,
                text        TEXT NOT NULL,
                kind        TEXT NOT NULL DEFAULT 'observation',
                source      TEXT NOT NULL DEFAULT 'user',
                tags        TEXT NOT NULL DEFAULT '[]',
                created_at  REAL NOT NULL,
                metadata    TEXT NOT NULL DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS corrections (
                id          TEXT PRIMARY KEY,
                original    TEXT NOT NULL,
                corrected   TEXT NOT NULL,
                reason      TEXT NOT NULL DEFAULT '',
                created_at  REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS commands (
                id            TEXT PRIMARY KEY,
                device_id     TEXT NOT NULL,
                type          TEXT NOT NULL,
                payload       TEXT NOT NULL DEFAULT '{}',
                status        TEXT NOT NULL DEFAULT 'pending',
                result        TEXT NOT NULL DEFAULT '',
                created_at    REAL NOT NULL,
                acknowledged_at REAL
            );

            CREATE INDEX IF NOT EXISTS idx_commands_device ON commands(device_id, status);
            CREATE INDEX IF NOT EXISTS idx_commands_created ON commands(created_at DESC);

            CREATE TABLE IF NOT EXISTS devices (
                device_id    TEXT PRIMARY KEY,
                name         TEXT NOT NULL DEFAULT '',
                platform     TEXT NOT NULL DEFAULT 'unknown',
                last_seen    REAL NOT NULL,
                registered_at REAL NOT NULL,
                status       TEXT NOT NULL DEFAULT 'offline'
            );

            CREATE INDEX IF NOT EXISTS idx_devices_last_seen ON devices(last_seen DESC);

            CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                text, content='memories', content_rowid='rowid'
            );

            CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                INSERT INTO memories_fts(rowid, text)
                VALUES (new.rowid, new.text);
            END;

            CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                INSERT INTO memories_fts(memories_fts, rowid, text)
                VALUES ('delete', old.rowid, old.text);
            END;

            CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                INSERT INTO memories_fts(memories_fts, rowid, text)
                VALUES ('delete', old.rowid, old.text);
                INSERT INTO memories_fts(rowid, text)
                VALUES (new.rowid, new.text);
            END;

            CREATE INDEX IF NOT EXISTS idx_memories_kind ON memories(kind);
            CREATE INDEX IF NOT EXISTS idx_memories_created ON memories(created_at DESC);
            """
        )
        self._conn.commit()

    # ------------------------------------------------------------------ #
    # Write
    # ------------------------------------------------------------------ #
    def add(
        self,
        text: str,
        kind: str = "observation",
        source: str = "user",
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store a single memory entry and return its record."""
        memory_id = uuid.uuid4().hex[:12]
        created_at = _now()
        self._conn.execute(
            """
            INSERT INTO memories (id, text, kind, source, tags, created_at, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                memory_id,
                text,
                kind,
                source,
                json.dumps(tags or [], ensure_ascii=False),
                created_at,
                json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )
        self._conn.commit()
        return {
            "id": memory_id,
            "text": text,
            "kind": kind,
            "source": source,
            "tags": tags or [],
            "created_at": created_at,
            "metadata": metadata or {},
        }

    def add_with_id(
        self,
        memory_id: str,
        text: str,
        kind: str = "observation",
        source: str = "user",
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        created_at: float | None = None,
    ) -> dict[str, Any]:
        """Store an entry with an explicit id (used for idempotent sync).

        Skips the insert if the id already exists, so re-syncing the same
        payload from a peer never duplicates data.
        """
        exists = self._conn.execute(
            "SELECT 1 FROM memories WHERE id = ?", (memory_id,)
        ).fetchone()
        if exists:
            return self.get(memory_id)  # type: ignore[return-value]
        timestamp = created_at if created_at is not None else _now()
        self._conn.execute(
            """
            INSERT INTO memories (id, text, kind, source, tags, created_at, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                memory_id,
                text,
                kind,
                source,
                json.dumps(tags or [], ensure_ascii=False),
                timestamp,
                json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )
        self._conn.commit()
        return {
            "id": memory_id,
            "text": text,
            "kind": kind,
            "source": source,
            "tags": tags or [],
            "created_at": timestamp,
            "metadata": metadata or {},
        }

    def has_memory(self, memory_id: str) -> bool:
        """Return True if a memory with this id already exists."""
        return (
            self._conn.execute("SELECT 1 FROM memories WHERE id = ?", (memory_id,)).fetchone()
            is not None
        )

    def has_correction(self, correction_id: str) -> bool:
        """Return True if a correction with this id already exists."""
        return (
            self._conn.execute("SELECT 1 FROM corrections WHERE id = ?", (correction_id,)).fetchone()
            is not None
        )

    def record_cycle_fact(self, text: str, tags: list[str] | None = None) -> dict[str, Any]:
        """Record the outcome of a reasoning cycle as a memory entry."""
        return self.add(text, kind="cycle_fact", source="core", tags=tags or ["cycle"])

    def record_correction_with_id(
        self, correction_id: str, original: str, corrected: str, reason: str = ""
    ) -> dict[str, Any]:
        """Record a correction with an explicit id (idempotent for sync)."""
        if self.has_correction(correction_id):
            row = self._conn.execute(
                "SELECT * FROM corrections WHERE id = ?", (correction_id,)
            ).fetchone()
            return self._row_to_dict(row)  # type: ignore[return-value]
        self._conn.execute(
            """
            INSERT INTO corrections (id, original, corrected, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (correction_id, original, corrected, reason, _now()),
        )
        self._conn.commit()
        return {"id": correction_id, "original": original, "corrected": corrected, "reason": reason}

    def record_correction(self, original: str, corrected: str, reason: str = "") -> dict[str, Any]:
        """Store a correction so the core can avoid repeating a mistake."""
        correction_id = uuid.uuid4().hex[:12]
        self._conn.execute(
            """
            INSERT INTO corrections (id, original, corrected, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (correction_id, original, corrected, reason, _now()),
        )
        self._conn.commit()
        return {
            "id": correction_id,
            "original": original,
            "corrected": corrected,
            "reason": reason,
        }

    # ------------------------------------------------------------------ #
    # Read
    # ------------------------------------------------------------------ #
    def search(self, query: str, limit: int = 10, kind: str | None = None) -> list[dict[str, Any]]:
        """Full-text search over memory with optional kind filter."""
        if not query or not query.strip():
            return self.recent(limit, kind=kind)

        # Escape FTS5 special characters in user input.
        safe_query = self._escape_fts(query.strip())
        sql = [
            "SELECT m.*, bm25(memories_fts) AS score",
            "FROM memories_fts",
            "JOIN memories m ON m.rowid = memories_fts.rowid",
            "WHERE memories_fts MATCH ?",
        ]
        params: list[Any] = [safe_query]
        if kind:
            sql.append("AND m.kind = ?")
            params.append(kind)
        sql.append("ORDER BY score ASC LIMIT ?")
        params.append(limit)
        rows = self._conn.execute(" ".join(sql), params).fetchall()
        return [self._row_to_dict(r, with_score=True) for r in rows]

    def recent(self, limit: int = 10, kind: str | None = None) -> list[dict[str, Any]]:
        """Return the most recent entries, optionally filtered by kind."""
        sql = "SELECT * FROM memories"
        params: list[Any] = []
        if kind:
            sql += " WHERE kind = ?"
            params.append(kind)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def recall(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Recall the most relevant memories for a prompt (RAG context)."""
        return self.search(query, limit=limit)

    def corrections(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return recent corrections (the mistakes the core must not repeat)."""
        rows = self._conn.execute(
            "SELECT * FROM corrections ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    # Commands (device update queue)
    # ------------------------------------------------------------------ #
    def issue_command(
        self, device_id: str, type: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Queue a command for a device (status=pending)."""
        command_id = uuid.uuid4().hex[:12]
        created_at = _now()
        self._conn.execute(
            """
            INSERT INTO commands (id, device_id, type, payload, status, result, created_at)
            VALUES (?, ?, ?, ?, 'pending', '', ?)
            """,
            (command_id, device_id, type, json.dumps(payload or {}, ensure_ascii=False), created_at),
        )
        self._conn.commit()
        return {
            "id": command_id,
            "device_id": device_id,
            "type": type,
            "payload": payload or {},
            "status": "pending",
            "created_at": created_at,
        }

    def poll_commands(self, device_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return pending commands for a device, oldest first."""
        rows = self._conn.execute(
            "SELECT * FROM commands WHERE device_id = ? AND status = 'pending' "
            "ORDER BY created_at ASC LIMIT ?",
            (device_id, limit),
        ).fetchall()
        return [self._command_to_dict(r) for r in rows]

    def acknowledge_command(
        self, command_id: str, status: str = "executed", result: str = ""
    ) -> dict[str, Any] | None:
        """Mark a command executed/acknowledged. Returns None if not found."""
        cursor = self._conn.execute(
            "UPDATE commands SET status = ?, result = ?, acknowledged_at = ? WHERE id = ?",
            (status, result, _now(), command_id),
        )
        self._conn.commit()
        if cursor.rowcount == 0:
            return None
        row = self._conn.execute("SELECT * FROM commands WHERE id = ?", (command_id,)).fetchone()
        return self._command_to_dict(row)

    def list_commands(self, limit: int = 20, status: str | None = None) -> list[dict[str, Any]]:
        """List commands, optionally filtered by status."""
        if status:
            rows = self._conn.execute(
                "SELECT * FROM commands WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM commands ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._command_to_dict(r) for r in rows]

    def _command_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "device_id": row["device_id"],
            "type": row["type"],
            "payload": json.loads(row["payload"]) if row["payload"] else {},
            "status": row["status"],
            "result": row["result"],
            "created_at": row["created_at"],
            "acknowledged_at": row["acknowledged_at"],
        }

    # ------------------------------------------------------------------ #
    # Device registry
    # ------------------------------------------------------------------ #
    def register_device(
        self, device_id: str, name: str = "", platform: str = "unknown"
    ) -> dict[str, Any]:
        """Register a device (or refresh it if already known)."""
        now = _now()
        self._conn.execute(
            """
            INSERT INTO devices (device_id, name, platform, last_seen, registered_at, status)
            VALUES (?, ?, ?, ?, ?, 'online')
            ON CONFLICT(device_id) DO UPDATE SET
                name = excluded.name,
                platform = excluded.platform,
                last_seen = excluded.last_seen,
                status = excluded.status
            """,
            (device_id, name, platform, now, now),
        )
        self._conn.commit()
        return self.get_device(device_id)  # type: ignore[return-value]

    def heartbeat(self, device_id: str) -> dict[str, Any] | None:
        """Mark a device as online and refresh its last-seen time."""
        self._conn.execute(
            "UPDATE devices SET last_seen = ?, status = 'online' WHERE device_id = ?",
            (_now(), device_id),
        )
        self._conn.commit()
        return self.get_device(device_id)

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM devices WHERE device_id = ?", (device_id,)).fetchone()
        if not row:
            return None
        return {
            "device_id": row["device_id"],
            "name": row["name"],
            "platform": row["platform"],
            "last_seen": row["last_seen"],
            "registered_at": row["registered_at"],
            "status": row["status"],
        }

    def list_devices(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM devices ORDER BY last_seen DESC"
        ).fetchall()
        return [
            {
                "device_id": r["device_id"],
                "name": r["name"],
                "platform": r["platform"],
                "last_seen": r["last_seen"],
                "registered_at": r["registered_at"],
                "status": r["status"],
            }
            for r in rows
        ]

    def get(self, memory_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def stats(self) -> dict[str, Any]:
        """Return aggregate statistics about the memory store."""
        total = self._conn.execute("SELECT COUNT(*) AS c FROM memories").fetchone()["c"]
        by_kind = {
            r["kind"]: r["c"]
            for r in self._conn.execute(
                "SELECT kind, COUNT(*) AS c FROM memories GROUP BY kind"
            ).fetchall()
        }
        corrections = self._conn.execute("SELECT COUNT(*) AS c FROM corrections").fetchone()["c"]
        return {
            "entries": total,
            "by_kind": by_kind,
            "corrections": corrections,
            "backend": "sqlite-fts5",
            "path": str(self.db_path),
        }

    def clear(self) -> int:
        """Delete all memory entries (used by tests/reset; returns count)."""
        count = self._conn.execute("SELECT COUNT(*) AS c FROM memories").fetchone()["c"]
        self._conn.execute("DELETE FROM memories")
        self._conn.execute("DELETE FROM corrections")
        self._conn.commit()
        return count

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _escape_fts(query: str) -> str:
        """Build an OR query of quoted tokens.

        Full-text search uses OR (any token may match) and bm25 ranking,
        which suits natural-language recall: a query like
        "ما وضع العقدة" still matches documents containing "العقدة".
        """
        cleaned = query.replace('"', " ").strip()
        if not cleaned:
            return ""
        tokens = [t for t in cleaned.split() if t]
        return " OR ".join(f'"{t}"' for t in tokens)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row, with_score: bool = False) -> dict[str, Any]:
        keys = row.keys()
        data: dict[str, Any] = {"id": row["id"], "created_at": row["created_at"]}
        # Columns that exist on the memories table.
        for col in ("text", "kind", "source"):
            if col in keys:
                data[col] = row[col]
        data["tags"] = json.loads(row["tags"]) if "tags" in keys else []
        data["metadata"] = json.loads(row["metadata"]) if "metadata" in keys else {}
        # Columns that exist on the corrections table.
        if "original" in keys:
            data.update(
                {
                    "original": row["original"],
                    "corrected": row["corrected"],
                    "reason": row["reason"],
                }
            )
        if with_score and "score" in keys:
            data["score"] = row["score"]
        return data

    def close(self) -> None:
        self._conn.close()


def get_memory_store(db_path: Path | str | None = None) -> MemoryStore:
    """Return a memory store, honouring an optional explicit path."""
    return MemoryStore(db_path)
