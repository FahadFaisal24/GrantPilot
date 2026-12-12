"""SQLite cache of successful LLM responses, keyed by a hash of the request.

Re-running the same demo profile costs zero tokens. Only metadata and model
output are stored, never API keys.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import asdict
from pathlib import Path

from .base import LLMRequest, LLMResponse, LLMUsage


def cache_key(provider_identity: str, request: LLMRequest) -> str:
    material = json.dumps(
        {
            "provider": provider_identity,
            "messages": request.messages,
            "schema": request.json_schema,
            "schema_name": request.schema_name,
            "max_output_tokens": request.max_output_tokens,
            "temperature": request.temperature,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class LLMCache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS llm_cache ("
                " key TEXT PRIMARY KEY, response_json TEXT NOT NULL,"
                " created_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            self._conn.commit()

    def get(self, key: str) -> LLMResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT response_json FROM llm_cache WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        data = json.loads(row[0])
        data["usage"] = LLMUsage(**data["usage"])
        data["cached"] = True
        return LLMResponse(**data)

    def put(self, key: str, response: LLMResponse) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO llm_cache (key, response_json) VALUES (?, ?)",
                (key, json.dumps(asdict(response), ensure_ascii=False)),
            )
            self._conn.commit()

    def get_raw(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT response_json FROM llm_cache WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def seed(self, path: Path) -> int:
        """Pre-fill from a committed seed file (fictional demo only). Existing rows are kept.
        Returns the number of rows added."""
        if not path.exists():
            return 0
        rows = json.loads(path.read_text(encoding="utf-8"))["entries"]
        with self._lock:
            before = self._conn.total_changes
            self._conn.executemany("INSERT OR IGNORE INTO llm_cache (key, response_json) VALUES (?, ?)",
                                   [(r["key"], r["response_json"]) for r in rows])
            self._conn.commit()
            return self._conn.total_changes - before

    def close(self) -> None:
        self._conn.close()
