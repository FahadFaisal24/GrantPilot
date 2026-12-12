"""Optional local provider (Ollama). Never required for development or judging."""
from __future__ import annotations

import time
from typing import Any

import httpx

from ..config import Settings
from .base import (
    LLMBadRequest,
    LLMModelUnavailable,
    LLMOutputInvalid,
    LLMProvider,
    LLMRequest,
    LLMRequestTooLarge,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
    LLMUsage,
    estimate_input_tokens,
    parse_json_output,
)


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, settings: Settings, *, client: httpx.Client | None = None):
        self.settings = settings
        self._client = client or httpx.Client(
            base_url=settings.ollama_base_url,
            timeout=httpx.Timeout(settings.llm_timeout_seconds * 3, connect=5.0),  # CPU inference is slow
        )

    @property
    def cache_identity(self) -> str:
        return f"ollama:{self.settings.ollama_model}"

    def status(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "configured": True,
            "plan": "local open-weight",
            "primary_model": self.settings.ollama_model,
            "fallback_model": None,
            "base_url": self.settings.ollama_base_url,
        }

    def complete(self, request: LLMRequest) -> LLMResponse:
        model = self.settings.ollama_model
        kw = {"provider": self.name, "model": model}
        if estimate_input_tokens(request) > self.settings.llm_max_input_tokens:
            raise LLMRequestTooLarge("Prompt exceeds LLM_MAX_INPUT_TOKENS.", **kw)

        payload: dict[str, Any] = {
            "model": model,
            "messages": request.messages,
            "stream": False,
            "options": {"temperature": request.temperature, "num_predict": request.max_output_tokens},
        }
        if request.json_schema is not None:
            payload["format"] = request.json_schema

        started = time.monotonic()
        try:
            resp = self._client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            raise LLMTimeout("Ollama timed out (local CPU inference may be too slow).", **kw) from exc
        except httpx.TransportError as exc:
            raise LLMUnavailable(
                f"Ollama is not reachable at {self.settings.ollama_base_url}. Is it running?", **kw
            ) from exc
        latency_ms = int((time.monotonic() - started) * 1000)

        if resp.status_code == 404:
            raise LLMModelUnavailable(f"Model '{model}' not found. Run: ollama pull {model}", **kw)
        if resp.status_code >= 500:
            raise LLMUnavailable(f"Ollama error {resp.status_code}: {resp.text[:200]}", **kw)
        if resp.status_code >= 400:
            raise LLMBadRequest(f"Ollama error {resp.status_code}: {resp.text[:200]}", **kw)

        try:
            data = resp.json()
            text = data["message"]["content"]
        except (ValueError, KeyError) as exc:
            raise LLMOutputInvalid("Unexpected response format from Ollama.", **kw) from exc
        if data.get("done_reason") == "length":
            raise LLMOutputInvalid("Output truncated at max_output_tokens.", **kw)

        p, c = int(data.get("prompt_eval_count", 0)), int(data.get("eval_count", 0))
        parsed = parse_json_output(text, **kw) if request.json_schema is not None else None
        return LLMResponse(
            text=text, provider=self.name, model=model,
            usage=LLMUsage(p, c, p + c), latency_ms=latency_ms, parsed=parsed,
            attempts=[f"{model}:ok"],
        )
