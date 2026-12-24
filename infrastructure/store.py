"""SQLite report snapshots and an exact-request data cache, kept out of Git."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY, code TEXT, name TEXT, question TEXT,
                    created_at TEXT, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY, payload TEXT NOT NULL
                );
            """)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=8)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def save(self, report):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO reports VALUES(:id,:code,:name,:question,:created_at,:payload)",
                {**report, "payload": json.dumps(report, ensure_ascii=False, allow_nan=False)},
            )

    def recent(self):
        with self.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT id,code,name,question,created_at FROM reports ORDER BY rowid DESC LIMIT 40"
                )
            ]

    def get(self, report_id):
        with self.connect() as conn:
            row = conn.execute("SELECT payload FROM reports WHERE id=?", (report_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def cache(self, key, card=None):
        with self.connect() as conn:
            if card is None:
                row = conn.execute("SELECT payload FROM cache WHERE key=?", (key,)).fetchone()
                return json.loads(row[0]) if row else None
            conn.execute(
                "INSERT OR REPLACE INTO cache VALUES (?, ?)",
                (key, json.dumps(card, ensure_ascii=False, allow_nan=False)),
            )
