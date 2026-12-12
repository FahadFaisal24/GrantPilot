"""Client-side sliding-window limiter mirroring the Groq Free-plan limits.

Staying under the limits ourselves avoids most 429s; server 429s are still
handled via `block_for(retry_after)`.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from .base import LLMRateLimited, LLMRequestTooLarge

WINDOW_SECONDS = 60.0


class SlidingWindowLimiter:
    def __init__(
        self,
        tpm: int,
        rpm: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.tpm = tpm
        self.rpm = rpm
        self._clock = clock
        self._sleep = sleep
        self._events: list[list[float]] = []  # [timestamp, tokens]
        self._blocked_until = 0.0
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        self._events = [e for e in self._events if now - e[0] < WINDOW_SECONDS]

    def wait_time(self, tokens: int) -> float:
        now = self._clock()
        self._prune(now)
        wait = max(0.0, self._blocked_until - now)
        if len(self._events) + 1 > self.rpm:
            oldest = self._events[len(self._events) - self.rpm]
            wait = max(wait, oldest[0] + WINDOW_SECONDS - now)
        used = sum(e[1] for e in self._events)
        if used + tokens > self.tpm:
            freed = 0.0
            for ts, tok in self._events:  # oldest first
                freed += tok
                if used - freed + tokens <= self.tpm:
                    wait = max(wait, ts + WINDOW_SECONDS - now)
                    break
        return wait

    def acquire(self, tokens: int, *, max_wait: float) -> list[float]:
        """Block until `tokens` fit, then reserve them. Returns a reservation."""
        if tokens > self.tpm:
            raise LLMRequestTooLarge(
                f"Request needs ~{tokens} tokens but the per-minute limit is {self.tpm}. "
                "Reduce the prompt or max_output_tokens."
            )
        with self._lock:
            wait = self.wait_time(tokens)
            if wait > max_wait:
                raise LLMRateLimited(
                    f"Rate limit would require waiting {wait:.0f}s (max {max_wait:.0f}s).",
                    retry_after=wait,
                )
            if wait > 0:
                self._sleep(wait)
            entry = [self._clock(), float(tokens)]
            self._events.append(entry)
            return entry

    def commit(self, reservation: list[float], actual_tokens: int) -> None:
        """Replace the estimate with the provider-reported token count."""
        with self._lock:
            reservation[1] = float(actual_tokens)

    def block_for(self, seconds: float) -> None:
        with self._lock:
            self._blocked_until = max(self._blocked_until, self._clock() + seconds)
