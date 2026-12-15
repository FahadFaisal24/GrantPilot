"""Replay-only provider for the static (in-browser) build.

A static site cannot hold an API key, so it calls no AI provider. Answers recorded for the fictional
demo (demo/llm_cache_seed.json) are served from the cache; anything else gets a clear "not available"
error and the AI step is reported as unavailable, exactly like LLM_PROVIDER=none.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .base import LLMNotConfigured, LLMProvider, LLMRequest, LLMResponse

NOT_AVAILABLE = ("This static version runs entirely in your browser and has no AI server: only the recorded "
                 "AI answers for the fictional demo are available. For live AI on your own description, run "
                 "GrantPilot locally with a free Groq key (see the README).")


class ReplayProvider(LLMProvider):
    name = "replay"

    def __init__(self, seed_path: Path):
        seed = json.loads(seed_path.read_text(encoding="utf-8"))
        self._identity = seed["provider_identity"]  # must match the recorded keys, e.g. "groq:<models>"
        models = self._identity.split(":", 1)[1].split("|") if ":" in self._identity else []
        self._model = models[0] if models else None

    @property
    def cache_identity(self) -> str:
        return self._identity

    def complete(self, request: LLMRequest) -> LLMResponse:
        raise LLMNotConfigured(NOT_AVAILABLE, provider=self.name)

    def status(self) -> dict[str, Any]:
        return {"provider": self.name, "configured": True, "mode": "replay", "plan": "recorded",
                "primary_model": self._model, "fallback_model": None}
