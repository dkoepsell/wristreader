"""A small key/value store (SQLite) for reading positions and BookFusion records."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)")
        self.db.commit()
        self.lock = threading.RLock()

    def get(self, key: str, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key: str, value) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (key, json.dumps(value)))
            self.db.commit()

    def put_many(self, items: dict) -> None:
        with self.lock:
            self.db.executemany("INSERT OR REPLACE INTO kv VALUES(?,?)",
                                [(k, json.dumps(v)) for k, v in items.items()])
            self.db.commit()

    def prefix(self, prefix: str) -> dict:
        with self.lock:
            rows = self.db.execute("SELECT key, value FROM kv WHERE key >= ? AND key < ?",
                                   (prefix, prefix + "￿")).fetchall()
        return {k[len(prefix):]: json.loads(v) for k, v in rows}
