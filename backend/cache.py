"""Persistent SQLite response cache with TTL and a max-entries cap."""
import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import time
from typing import Any, Optional

log = logging.getLogger("cache")


def make_key(payload: dict) -> str:
    """Stable hash of everything that can change the answer (messages, params, provider chain)."""
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ResponseCache:
    def __init__(self, path: str, ttl: int, max_entries: int, enabled: bool = True):
        self.path, self.ttl, self.max_entries, self.enabled = path, ttl, max_entries, enabled
        self.hits = 0
        self.misses = 0
        self._lock = asyncio.Lock()
        self._conn: Optional[sqlite3.Connection] = None
        self.ok = False
        if enabled:
            self._open()

    def _open(self) -> None:
        try:
            if self.path != ":memory:":
                os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            self._conn = sqlite3.connect(self.path, check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT NOT NULL,"
                " created_at REAL NOT NULL, expires_at REAL NOT NULL, last_used REAL NOT NULL)"
            )
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_expires ON cache(expires_at)")
            self._conn.commit()
            self.ok = True
        except Exception as exc:  # cache must never take the API down
            log.error("cache disabled, could not open %s: %s", self.path, exc)
            self.ok = False

    # sync helpers run in a thread so the event loop is never blocked
    def _get(self, key: str) -> Optional[Any]:
        now = time.time()
        row = self._conn.execute("SELECT value, expires_at FROM cache WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        if row[1] <= now:
            self._conn.execute("DELETE FROM cache WHERE key=?", (key,))
            self._conn.commit()
            return None
        self._conn.execute("UPDATE cache SET last_used=? WHERE key=?", (now, key))
        self._conn.commit()
        return json.loads(row[0])

    def _set(self, key: str, value: Any) -> None:
        now = time.time()
        self._conn.execute(
            "INSERT OR REPLACE INTO cache(key,value,created_at,expires_at,last_used) VALUES (?,?,?,?,?)",
            (key, json.dumps(value, ensure_ascii=False), now, now + self.ttl, now),
        )
        self._conn.execute("DELETE FROM cache WHERE expires_at<=?", (now,))
        (count,) = self._conn.execute("SELECT COUNT(*) FROM cache").fetchone()
        if count > self.max_entries:
            self._conn.execute(
                "DELETE FROM cache WHERE key IN (SELECT key FROM cache ORDER BY last_used ASC LIMIT ?)",
                (count - self.max_entries,),
            )
        self._conn.commit()

    def _size(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM cache WHERE expires_at>?", (time.time(),)).fetchone()[0]

    async def get(self, key: str) -> Optional[Any]:
        if not (self.enabled and self.ok):
            return None
        try:
            async with self._lock:
                value = await asyncio.to_thread(self._get, key)
        except Exception as exc:
            log.warning("cache read failed: %s", exc)
            return None
        if value is None:
            self.misses += 1
        else:
            self.hits += 1
        return value

    async def set(self, key: str, value: Any) -> None:
        if not (self.enabled and self.ok):
            return
        try:
            async with self._lock:
                await asyncio.to_thread(self._set, key, value)
        except Exception as exc:
            log.warning("cache write failed: %s", exc)

    async def stats(self) -> dict:
        size = 0
        if self.enabled and self.ok:
            try:
                async with self._lock:
                    size = await asyncio.to_thread(self._size)
            except Exception:
                pass
        return {
            "enabled": self.enabled, "healthy": self.ok, "entries": size, "max_entries": self.max_entries,
            "ttl_seconds": self.ttl, "hits": self.hits, "misses": self.misses,
        }

    def close(self) -> None:
        if self._conn:
            self._conn.close()
