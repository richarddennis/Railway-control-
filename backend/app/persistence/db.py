"""Persistence layer.

SQLite is the default store (permitted for initial development); the access
surface is deliberately small and SQL-based so PostgreSQL can be adopted via
RCC_DATABASE_URL in a later iteration (see docs/LIMITATIONS.md).

Stores: users, saved layouts, locomotive profiles, operational state
snapshots (for restart recovery) and a bounded event history.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Optional


class Database:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS layouts (
                name TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS locos (
                id TEXT PRIMARY KEY,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS kv_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY,
                ts REAL NOT NULL,
                level TEXT NOT NULL,
                source TEXT NOT NULL,
                message TEXT NOT NULL,
                context TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
            """)
            self._conn.commit()
        self._events_since_trim = 0

    # -- users -------------------------------------------------------------
    def upsert_user(self, username: str, password_hash: str, role: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,?,?) "
                "ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash, role=excluded.role",
                (username, password_hash, role, time.time()))
            self._conn.commit()

    def get_user(self, username: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE username=?",
                                     (username,)).fetchone()
        return dict(row) if row else None

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT username, role, created_at FROM users ORDER BY username").fetchall()
        return [dict(r) for r in rows]

    def delete_user(self, username: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM users WHERE username=?", (username,))
            self._conn.commit()
            return cur.rowcount > 0

    # -- layouts -------------------------------------------------------------
    def save_layout(self, name: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO layouts(name,data,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (name, json.dumps(data), time.time()))
            self._conn.commit()

    def load_layout(self, name: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT data FROM layouts WHERE name=?",
                                     (name,)).fetchone()
        return json.loads(row["data"]) if row else None

    def list_layouts(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute("SELECT name FROM layouts ORDER BY name").fetchall()
        return [r["name"] for r in rows]

    # -- locos ----------------------------------------------------------------
    def save_loco(self, loco_id: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO locos(id,data) VALUES(?,?) "
                "ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                (loco_id, json.dumps(data)))
            self._conn.commit()

    def delete_loco(self, loco_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM locos WHERE id=?", (loco_id,))
            self._conn.commit()

    def load_locos(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT data FROM locos").fetchall()
        return [json.loads(r["data"]) for r in rows]

    # -- operational state snapshot --------------------------------------------
    def save_snapshot(self, snapshot: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv_state(key,value,updated_at) VALUES('snapshot',?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (json.dumps(snapshot), time.time()))
            self._conn.commit()

    def load_snapshot(self) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM kv_state WHERE key='snapshot'").fetchone()
        return json.loads(row["value"]) if row else None

    # -- events ------------------------------------------------------------------
    def save_event(self, ev: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO events(id,ts,level,source,message,context) "
                "VALUES(?,?,?,?,?,?)",
                (ev.id, ev.ts, ev.level, ev.source, ev.message, json.dumps(ev.context)))
            # Bound the table, but amortise the trim: it is an O(n log n) sweep,
            # so running it on every insert turns event bursts into a tick-latency
            # problem. Every 100 inserts is often enough to keep it bounded.
            self._events_since_trim += 1
            if self._events_since_trim >= 100:
                self._events_since_trim = 0
                self._conn.execute(
                    "DELETE FROM events WHERE ts < "
                    "(SELECT MIN(ts) FROM (SELECT ts FROM events ORDER BY ts DESC LIMIT 5000))")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
