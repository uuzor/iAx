"""Control-plane store: users, job ownership, idempotency.

MemoryStore is the default (hackathon demo, single process). PostgresStore
targets Neon via DATABASE_URL for anything multi-user and durable. Same
interface; flip with one env var.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_api_key() -> str:
    return "pas_" + secrets.token_hex(24)


@dataclass
class User:
    id: str
    sprite_name: str
    sprite_url: str
    key_hash: str
    created_at: str


class MemoryStore:
    def __init__(self) -> None:
        self.users: dict[str, User] = {}
        self.by_key: dict[str, str] = {}  # key_hash -> user_id
        self.jobs: dict[str, str] = {}  # job_id -> user_id
        self.chats: dict[str, str] = {}  # chat_id -> user_id
        self.bots: dict[str, str] = {}  # bot_id -> user_id
        self.idem: dict[str, dict] = {}  # (user_id, idempotency_key) -> response

    def create_user(self, user_id: str, sprite_name: str, sprite_url: str) -> tuple[User, str]:
        raw = new_api_key()
        user = User(
            id=user_id,
            sprite_name=sprite_name,
            sprite_url=sprite_url,
            key_hash=hash_key(raw),
            created_at=utcnow(),
        )
        self.users[user_id] = user
        self.by_key[user.key_hash] = user_id
        return user, raw

    def get_user(self, user_id: str) -> User | None:
        return self.users.get(user_id)

    def auth(self, raw_key: str) -> User | None:
        user_id = self.by_key.get(hash_key(raw_key))
        return self.users.get(user_id) if user_id else None

    def own_job(self, user_id: str, job_id: str) -> None:
        self.jobs[job_id] = user_id

    def job_owner(self, job_id: str) -> str | None:
        return self.jobs.get(job_id)

    def user_jobs(self, user_id: str) -> list[str]:
        return [j for j, u in self.jobs.items() if u == user_id]

    def idem_get(self, user_id: str, key: str) -> dict | None:
        return self.idem.get(f"{user_id}\0{key}")

    def idem_put(self, user_id: str, key: str, response: dict) -> None:
        self.idem[f"{user_id}\0{key}"] = response

    def own_chat(self, user_id: str, chat_id: str) -> None:
        self.chats[chat_id] = user_id

    def chat_owner(self, chat_id: str) -> str | None:
        return self.chats.get(chat_id)

    def own_bot(self, user_id: str, bot_id: str) -> None:
        self.bots[bot_id] = user_id

    def bot_owner(self, bot_id: str) -> str | None:
        if bot_id == "default":
            return None  # shared; readable by all, writable by none
        return self.bots.get(bot_id)


POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  sprite_name TEXT NOT NULL,
  sprite_url TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY,
  user_id TEXT REFERENCES users(id),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS idempotency (
  user_id TEXT NOT NULL,
  idem_key TEXT NOT NULL,
  response TEXT NOT NULL,
  PRIMARY KEY(user_id, idem_key)
);
CREATE TABLE IF NOT EXISTS chats (
  chat_id TEXT PRIMARY KEY,
  user_id TEXT REFERENCES users(id),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bots (
  bot_id TEXT PRIMARY KEY,
  user_id TEXT REFERENCES users(id),
  created_at TEXT NOT NULL
);
"""


class PostgresStore(MemoryStore):
    """Neon-backed store. Same API; tables created on first use."""

    def __init__(self, dsn: str) -> None:
        super().__init__()
        self._dsn = dsn
        self._ready = False

    def _conn(self):  # lazy import: psycopg only needed with DATABASE_URL
        import psycopg

        conn = psycopg.connect(self._dsn)
        if not self._ready:
            with conn.cursor() as cur:
                cur.execute(POSTGRES_SCHEMA)
            conn.commit()
            self._ready = True
        return conn

    def create_user(self, user_id: str, sprite_name: str, sprite_url: str) -> tuple[User, str]:
        raw = new_api_key()
        user = User(user_id, sprite_name, sprite_url, hash_key(raw), utcnow())
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users(id, sprite_name, sprite_url, key_hash, created_at)"
                " VALUES (%s, %s, %s, %s, %s)",
                (user.id, user.sprite_name, user.sprite_url, user.key_hash, user.created_at),
            )
        return user, raw

    def get_user(self, user_id: str) -> User | None:
        with self._conn() as conn, conn.cursor() as cur:
            row = cur.execute(
                "SELECT id, sprite_name, sprite_url, key_hash, created_at FROM users WHERE id=%s",
                (user_id,),
            ).fetchone()
            return User(*row) if row else None

    def auth(self, raw_key: str) -> User | None:
        with self._conn() as conn, conn.cursor() as cur:
            row = cur.execute(
                "SELECT id, sprite_name, sprite_url, key_hash, created_at FROM users WHERE key_hash=%s",
                (hash_key(raw_key),),
            ).fetchone()
            return User(*row) if row else None

    def own_job(self, user_id: str, job_id: str) -> None:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO jobs(job_id, user_id, created_at) VALUES (%s, %s, %s)"
                " ON CONFLICT(job_id) DO NOTHING",
                (job_id, user_id, utcnow()),
            )

    def job_owner(self, job_id: str) -> str | None:
        with self._conn() as conn, conn.cursor() as cur:
            row = cur.execute("SELECT user_id FROM jobs WHERE job_id=%s", (job_id,)).fetchone()
            return row[0] if row else None

    def user_jobs(self, user_id: str) -> list[str]:
        with self._conn() as conn, conn.cursor() as cur:
            rows = cur.execute("SELECT job_id FROM jobs WHERE user_id=%s", (user_id,)).fetchall()
            return [r[0] for r in rows]

    def own_chat(self, user_id: str, chat_id: str) -> None:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO chats(chat_id, user_id, created_at) VALUES (%s, %s, %s)"
                " ON CONFLICT(chat_id) DO NOTHING",
                (chat_id, user_id, utcnow()),
            )

    def chat_owner(self, chat_id: str) -> str | None:
        with self._conn() as conn, conn.cursor() as cur:
            row = cur.execute("SELECT user_id FROM chats WHERE chat_id=%s", (chat_id,)).fetchone()
            return row[0] if row else None

    def own_bot(self, user_id: str, bot_id: str) -> None:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO bots(bot_id, user_id, created_at) VALUES (%s, %s, %s)"
                " ON CONFLICT(bot_id) DO NOTHING",
                (bot_id, user_id, utcnow()),
            )

    def bot_owner(self, bot_id: str) -> str | None:
        if bot_id == "default":
            return None
        with self._conn() as conn, conn.cursor() as cur:
            row = cur.execute("SELECT user_id FROM bots WHERE bot_id=%s", (bot_id,)).fetchone()
            return row[0] if row else None

    def idem_get(self, user_id: str, key: str) -> dict | None:
        import json

        with self._conn() as conn, conn.cursor() as cur:
            row = cur.execute(
                "SELECT response FROM idempotency WHERE user_id=%s AND idem_key=%s",
                (user_id, key),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def idem_put(self, user_id: str, key: str, response: dict) -> None:
        import json

        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO idempotency(user_id, idem_key, response) VALUES (%s, %s, %s)"
                " ON CONFLICT(user_id, idem_key) DO NOTHING",
                (user_id, key, json.dumps(response)),
            )


def open_store() -> MemoryStore:
    dsn = os.environ.get("DATABASE_URL", "")
    if dsn:
        return PostgresStore(dsn)
    return MemoryStore()
