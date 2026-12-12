"""LLMService: the single entry point agents use.

Adds caching, Pydantic validation of structured output, and a metadata-only
call log (data/llm_calls.jsonl) used for the AI Disclosure token/call figures.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .base import (LLMBudgetExceeded, LLMError, LLMOutputInvalid, LLMProvider, LLMRequest, LLMResponse,
                   estimate_input_tokens)
from .cache import LLMCache, cache_key

T = TypeVar("T", bound=BaseModel)


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic schema adapted for strict structured output:
    every object lists all properties as required and forbids extras."""
    schema = model.model_json_schema()

    def walk(node: Any) -> None:
        """`node` is always a schema object (never a name->schema mapping)."""
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        if node.get("type") == "object" and "properties" in node:
            node["required"] = list(node["properties"].keys())
            node["additionalProperties"] = False
        node.pop("default", None)
        node.pop("title", None)
        for key, value in node.items():
            if key in ("properties", "$defs"):  # mappings of name -> schema
                for sub in value.values():
                    walk(sub)
            elif isinstance(value, (dict, list)):
                walk(value)

    walk(schema)
    return schema


class LLMService:
    def __init__(self, provider: LLMProvider, *, cache: LLMCache | None = None, call_log: Path | None = None,
                 daily_token_budget: int = 0):
        self.provider = provider
        self.cache = cache
        self.call_log = call_log
        self.daily_token_budget = max(0, daily_token_budget)
        self._budget_lock = threading.Lock()
        self._day = _utc_day()
        self._used = self._tokens_logged_today() if self.daily_token_budget else 0

    # ---------------------------------------------------------------- daily budget
    def _tokens_logged_today(self) -> int:
        """Provider tokens already spent today (UTC), from the call log, so a restart does not reset
        the budget while the log survives. Cache hits cost nothing and are not counted."""
        if not self.call_log or not self.call_log.exists():
            return 0
        used = 0
        with self.call_log.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if r.get("ts", "").startswith(self._day) and not r.get("cached"):
                    used += int(r.get("total_tokens") or 0)
        return used

    def _reserve(self, request: LLMRequest) -> None:
        if not self.daily_token_budget:
            return
        with self._budget_lock:
            if (today := _utc_day()) != self._day:
                self._day, self._used = today, 0
            need = estimate_input_tokens(request) + request.max_output_tokens
            if self._used + need > self.daily_token_budget:
                raise LLMBudgetExceeded(
                    "This deployment's daily AI budget is used up. The AI steps are paused until "
                    "midnight UTC; everything else keeps working.", provider=self.provider.name)

    def _spend(self, tokens: int) -> None:
        if self.daily_token_budget:
            with self._budget_lock:
                self._used += tokens

    def budget_status(self) -> dict[str, Any]:
        if not self.daily_token_budget:
            return {"daily_token_budget": None}
        with self._budget_lock:
            if _utc_day() != self._day:
                self._day, self._used = _utc_day(), 0
            return {"daily_token_budget": self.daily_token_budget, "used_today": self._used,
                    "remaining_today": max(0, self.daily_token_budget - self._used)}

    def complete(self, request: LLMRequest, *, purpose: str = "unspecified") -> LLMResponse:
        key = cache_key(self.provider.cache_identity, request)
        if self.cache and (hit := self.cache.get(key)):
            self._log(purpose, hit, None)
            return hit
        try:
            self._reserve(request)
            response = self.provider.complete(request)
        except LLMError as exc:
            self._log(purpose, None, exc)
            raise
        self._spend(response.usage.total_tokens)
        if self.cache:
            self.cache.put(key, response)
        self._log(purpose, response, None)
        return response

    def complete_structured(
        self,
        messages: list[dict[str, str]],
        output_model: type[T],
        *,
        purpose: str,
        max_output_tokens: int = 1200,
        temperature: float = 0.2,
    ) -> tuple[T, LLMResponse]:
        request = LLMRequest(
            messages=messages,
            json_schema=strict_json_schema(output_model),
            schema_name=output_model.__name__,
            max_output_tokens=max_output_tokens,
            temperature=temperature,
        )
        response = self.complete(request, purpose=purpose)
        try:
            return output_model.model_validate(response.parsed), response
        except ValidationError as exc:
            raise LLMOutputInvalid(
                f"Output does not match {output_model.__name__}: {exc.error_count()} error(s).",
                provider=response.provider,
                model=response.model,
            ) from exc

    def _log(self, purpose: str, response: LLMResponse | None, error: LLMError | None) -> None:
        if not self.call_log:
            return
        record: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "purpose": purpose,
            "provider": self.provider.name,
        }
        if response:
            record.update(
                model=response.model,
                cached=response.cached,
                prompt_tokens=response.usage.prompt_tokens,
                completion_tokens=response.usage.completion_tokens,
                total_tokens=response.usage.total_tokens,
                latency_ms=response.latency_ms,
                attempts=response.attempts,
            )
        if error:
            record["error"] = error.to_dict()
        self.call_log.parent.mkdir(parents=True, exist_ok=True)
        with self.call_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
