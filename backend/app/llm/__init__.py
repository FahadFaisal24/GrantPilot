"""LLM layer. Agents import from here; providers are chosen by configuration.

The deterministic eligibility engine, evidence verifier and ranker must NOT
import this package.
"""
from __future__ import annotations

from typing import Any

from ..config import Settings
from .base import (
    LLMError,
    LLMNotConfigured,
    LLMProvider,
    LLMRequest,
    LLMResponse,
)
from .cache import LLMCache
from .service import LLMService


class DisabledProvider(LLMProvider):
    """LLM_PROVIDER=none: every LLM step reports LLM_NOT_CONFIGURED."""

    name = "none"

    def complete(self, request: LLMRequest) -> LLMResponse:
        raise LLMNotConfigured(
            "LLM steps are disabled (LLM_PROVIDER=none). Deterministic eligibility, "
            "verification and ranking still run.",
            provider=self.name,
        )

    def status(self) -> dict[str, Any]:
        return {"provider": self.name, "configured": False, "primary_model": None, "fallback_model": None}


def build_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "groq":
        from .groq_provider import GroqProvider

        return GroqProvider(settings)
    if settings.llm_provider == "ollama":
        from .ollama_provider import OllamaProvider

        return OllamaProvider(settings)
    if settings.llm_provider == "none":
        return DisabledProvider()
    raise ValueError(f"Unknown LLM_PROVIDER '{settings.llm_provider}' (use groq, ollama or none).")


def build_service(settings: Settings) -> LLMService:
    cache = LLMCache(settings.llm_cache_path) if settings.llm_cache_enabled else None
    if cache and settings.llm_cache_seed_path:
        # Fictional demo answers recorded once: the demo costs 0 tokens even on a fresh, ephemeral disk.
        cache.seed(settings.llm_cache_seed_path)
    return LLMService(build_provider(settings), cache=cache, call_log=settings.llm_call_log_path,
                      daily_token_budget=settings.llm_daily_token_budget)


__all__ = ["LLMError", "LLMService", "LLMRequest", "LLMResponse", "build_provider", "build_service"]
