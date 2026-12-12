"""Abuse protection for the two AI endpoints on shared deployments.

* per-client limit: at most N AI requests per client per rolling hour;
* concurrency cap: at most M AI requests in flight; extra ones are refused at once (no queueing),
  so slow provider calls cannot tie up the server's worker threads.

Both are in-memory (one process). They are a courtesy layer: a client can change its IP or, when
proxy headers are trusted, spoof X-Forwarded-For. The hard guarantee is the app-wide daily token
budget in LLMService (LLM_DAILY_TOKEN_BUDGET).
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Iterator

from fastapi import Request

from ..cases.orchestrator import TooManyRequests

WINDOW_SECONDS = 3600.0
MAX_TRACKED_CLIENTS = 10_000


class AIGuard:
    def __init__(self, per_client_per_hour: int = 0, max_concurrent: int = 0, trust_proxy_headers: bool = False,
                 clock=time.monotonic):
        self.per_client_per_hour = max(0, per_client_per_hour)
        self.max_concurrent = max(0, max_concurrent)
        self.trust_proxy_headers = trust_proxy_headers
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}
        self._in_flight = 0

    @property
    def enabled(self) -> bool:
        return bool(self.per_client_per_hour or self.max_concurrent)

    def client_key(self, request: Request) -> str:
        if self.trust_proxy_headers:
            forwarded = request.headers.get("x-forwarded-for", "")
            first = forwarded.split(",")[0].strip()
            if first:
                return first
        return request.client.host if request.client else "unknown"

    def _check_rate(self, key: str) -> None:
        now = self._clock()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= self.per_client_per_hour:
            wait_min = max(1, int((hits[0] + WINDOW_SECONDS - now) / 60) + 1)
            raise TooManyRequests(
                f"AI request limit reached for this demo ({self.per_client_per_hour} per hour). "
                f"Try again in about {wait_min} min; everything else keeps working.")
        hits.append(now)
        if len(self._hits) > MAX_TRACKED_CLIENTS:  # drop clients with no recent requests
            for k in [k for k, h in self._hits.items() if not h or h[-1] <= now - WINDOW_SECONDS]:
                del self._hits[k]

    def __call__(self, request: Request) -> Iterator[None]:
        """FastAPI dependency wrapping one AI request."""
        if not self.enabled:
            yield
            return
        with self._lock:
            if self.max_concurrent and self._in_flight >= self.max_concurrent:
                raise TooManyRequests("The AI assistant is busy with other requests. Please retry in a minute.")
            if self.per_client_per_hour:
                self._check_rate(self.client_key(request))
            self._in_flight += 1
        try:
            yield
        finally:
            with self._lock:
                self._in_flight -= 1
