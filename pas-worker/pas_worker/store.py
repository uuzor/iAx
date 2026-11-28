"""Worker SQLite access. Single-writer (one lock), WAL mode.

Every stage commits its rows plus the new `jobs.stage` in ONE transaction
via checkpoint(), so resume-after-crash never sees a half-written stage.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pas_common

SCHEMA_PATH = Path(pas_common.__file__).parent / "sql" / "schema.sql"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA_PATH.read_text())
            conn.execute(
                "INSERT OR IGNORE INTO schema_version(version, applied_at)"
                " VALUES (1, ?)",
                (utcnow(),),
            )
            self._migrate(conn)

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """Idempotent column backfills for databases created pre-replatform."""
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(conversations)").fetchall()
        }
        if "bot_id" not in cols:
            conn.execute("ALTER TABLE conversations ADD COLUMN bot_id TEXT NOT NULL DEFAULT 'default'")
        if "title" not in cols:
            conn.execute("ALTER TABLE conversations ADD COLUMN title TEXT NOT NULL DEFAULT ''")
        conn.commit()

    # -- jobs ------------------------------------------------------------
    def create_job(self, job_id: str, kind: str, question: str | None) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO jobs(id, kind, question, status, stage,"
                " created_at) VALUES (?, ?, ?, 'queued', 'queued', ?)",
                (job_id, kind, question, utcnow()),
            )

    def get_job(self, job_id: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return dict(row) if row else None

    def set_status(
        self, job_id: str, status: str, finished: bool = False
    ) -> None:
        with self._lock, self._connect() as conn:
            if finished:
                conn.execute(
                    "UPDATE jobs SET status=?, finished_at=? WHERE id=?",
                    (status, utcnow(), job_id),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET status=? WHERE id=?", (status, job_id)
                )

    def _transact(
        self, job_id: str, stage: str | None, writes: Callable[[sqlite3.Cursor], None]
    ) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                writes(conn.cursor())
                if stage is not None:
                    conn.execute("UPDATE jobs SET stage=? WHERE id=?", (stage, job_id))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def checkpoint(
        self, job_id: str, stage: str, writes: Callable[[sqlite3.Cursor], None]
    ) -> None:
        """Run writes(cursor) + stage advance atomically."""
        self._transact(job_id, stage, writes)

    def commit(
        self, job_id: str, writes: Callable[[sqlite3.Cursor], None]
    ) -> None:
        """Run writes(cursor) atomically without touching the stage pointer."""
        self._transact(job_id, None, writes)

    def set_stage(self, job_id: str, stage: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE jobs SET stage=? WHERE id=?", (stage, job_id))

    def resumable_jobs(self) -> list[dict]:
        """Jobs left running/queued by a dead worker, for boot resume."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status IN ('queued','running')"
                " ORDER BY created_at"
            ).fetchall()
            return [dict(r) for r in rows]

    # -- upserts (re-running a stage is a no-op) --------------------------
    @staticmethod
    def upsert_source(cur: sqlite3.Cursor, row: dict) -> None:
        cur.execute(
            "INSERT INTO sources(id, url, accessed_at, sha256, s3_key, domain,"
            " is_primary) VALUES (:id, :url, :accessed_at, :sha256, :s3_key,"
            " :domain, :is_primary)"
            " ON CONFLICT(id) DO UPDATE SET sha256=excluded.sha256,"
            " s3_key=excluded.s3_key",
            row,
        )

    @staticmethod
    def upsert_record(cur: sqlite3.Cursor, row: dict) -> None:
        cur.execute(
            "INSERT INTO records(id, job_id, kind, title, sponsor, deadline,"
            " eligibility_json, amount, source_id, quote, status,"
            " eligibility_decision, eligibility_confidence, flag_reason)"
            " VALUES (:id, :job_id, :kind, :title, :sponsor, :deadline,"
            " :eligibility_json, :amount, :source_id, :quote, :status,"
            " :eligibility_decision, :eligibility_confidence, :flag_reason)"
            " ON CONFLICT(id) DO UPDATE SET status=excluded.status,"
            " flag_reason=excluded.flag_reason,"
            " eligibility_decision=excluded.eligibility_decision,"
            " eligibility_confidence=excluded.eligibility_confidence",
            row,
        )

    @staticmethod
    def upsert_artifact(cur: sqlite3.Cursor, row: dict) -> None:
        cur.execute(
            "INSERT INTO artifacts(id, job_id, s3_key, kind, sha256, bytes,"
            " created_at) VALUES (:id, :job_id, :s3_key, :kind, :sha256,"
            " :bytes, :created_at)"
            " ON CONFLICT(s3_key) DO NOTHING",
            row,
        )

    # -- job_state KV ---------------------------------------------------
    @staticmethod
    def save_state(
        cur: sqlite3.Cursor, job_id: str, key: str, value: str
    ) -> None:
        cur.execute(
            "INSERT OR REPLACE INTO job_state(job_id, key, value, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (job_id, key, value, utcnow()),
        )

    def set_state(self, job_id: str, key: str, value: str) -> None:
        with self._lock, self._connect() as conn:
            self.save_state(conn.cursor(), job_id, key, value)

    def get_state(self, job_id: str, key: str) -> str | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM job_state WHERE job_id=? AND key=?",
                (job_id, key),
            ).fetchone()
            return row[0] if row else None

    # -- reads ------------------------------------------------------------
    def get_source(self, source_id: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sources WHERE id=?", (source_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_records(self, job_id: str) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM records WHERE job_id=? ORDER BY title", (job_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def list_artifacts(self, job_id: str) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE job_id=?", (job_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # -- conversations ----------------------------------------------------
    def create_conversation(
        self, conv_id: str, bot_id: str = "default", title: str = ""
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO conversations(id, bot_id, title, created_at)"
                " VALUES (?, ?, ?, ?)",
                (conv_id, bot_id, title, utcnow()),
            )

    def add_message(
        self, conv_id: str, role: str, content: str, tool_name: str | None = None
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO messages(conv_id, role, content, tool_name, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (conv_id, role, content, tool_name, utcnow()),
            )

    def list_messages(self, conv_id: str, limit: int = 50) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, tool_name, created_at FROM messages"
                " WHERE conv_id=? ORDER BY id DESC LIMIT ?",
                (conv_id, limit),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def create_bot(
        self, bot_id: str, name: str, instructions: str = "",
        tools: list[str] | None = None, model: str = "",
    ) -> None:
        import json as _json

        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO bots(id, name, instructions, tools_json,"
                " model, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (bot_id, name, instructions, _json.dumps(tools or []), model, utcnow()),
            )

    def get_bot(self, bot_id: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM bots WHERE id=?", (bot_id,)).fetchone()
            return dict(row) if row else None

    def list_bots(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM bots ORDER BY created_at").fetchall()
            return [dict(r) for r in rows]

    def delete_bot(self, bot_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM bots WHERE id=?", (bot_id,))

    def add_task_event(self, job_id: str, kind: str, payload: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO task_events(job_id, kind, payload, created_at)"
                " VALUES (?, ?, ?, ?)",
                (job_id, kind, payload, utcnow()),
            )

    def list_task_events(self, job_id: str) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT kind, payload, created_at FROM task_events"
                " WHERE job_id=? ORDER BY id",
                (job_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_conversation(self, conv_id: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id=?", (conv_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_conversations(self, limit: int = 20) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT c.id, c.created_at,"
                " (SELECT content FROM messages WHERE conv_id=c.id AND role='user'"
                " ORDER BY id LIMIT 1) AS first_message"
                " FROM conversations c ORDER BY c.created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # -- notification outbox ----------------------------------------------
    def enqueue_notification(
        self, notif_id: str, job_id: str, channel: str
    ) -> bool:
        """Insert pending row. False if this job+channel already exists."""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO notifications(id, job_id, channel,"
                " status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (notif_id, job_id, channel, utcnow()),
            )
            return cur.rowcount == 1

    def mark_notification_sent(
        self, job_id: str, channel: str, external_id: str | None
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE notifications SET status='sent', external_id=?,"
                " sent_at=? WHERE job_id=? AND channel=?",
                (external_id, utcnow(), job_id, channel),
            )

    def get_notification(self, job_id: str, channel: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM notifications WHERE job_id=? AND channel=?",
                (job_id, channel),
            ).fetchone()
            return dict(row) if row else None

    def pending_notifications(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM notifications WHERE status='pending'"
            ).fetchall()
            return [dict(r) for r in rows]
