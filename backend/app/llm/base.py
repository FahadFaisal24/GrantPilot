"""Provider-agnostic LLM contracts and explicit error types.

Agent logic depends only on this module, never on a concrete provider.
"""
from __future__ import annotations

import json
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------- errors


class LLMError(Exception):
    """Base class. `code` is a stable identifier surfaced to the UI/audit log."""

    code = "LLM_ERROR"

    def __init__(self, message: str, *, provider: str | None = None, model: str | None = None):
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.model = model

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "provider": self.provider, "model": self.model}


class LLMNotConfigured(LLMError):
    code = "LLM_NOT_CONFIGURED"


class LLMAuthError(LLMError):
    code = "LLM_AUTH_FAILED"


class LLMAccessDenied(LLMError):
    """Provider refuses this network/region (HTTP 403), independent of the key."""

    code = "LLM_ACCESS_DENIED"


class LLMRateLimited(LLMError):
    code = "LLM_RATE_LIMITED"

    def __init__(self, message: str, *, retry_after: float | None = None, **kw: Any):
        super().__init__(message, **kw)
        self.retry_after = retry_after

    def to_dict(self) -> dict[str, Any]:
        return {**super().to_dict(), "retry_after": self.retry_after}


class LLMBudgetExceeded(LLMError):
    """The deployment's daily token budget (LLM_DAILY_TOKEN_BUDGET) is used up; no request is sent."""

    code = "LLM_DAILY_BUDGET_REACHED"


class LLMTimeout(LLMError):
    code = "LLM_TIMEOUT"


class LLMModelUnavailable(LLMError):
    code = "LLM_MODEL_UNAVAILABLE"


class LLMUnavailable(LLMError):
    """Provider unreachable or server-side (5xx) failure."""

    code = "LLM_UNAVAILABLE"


class LLMBadRequest(LLMError):
    code = "LLM_BAD_REQUEST"


class LLMRequestTooLarge(LLMError):
    code = "LLM_REQUEST_TOO_LARGE"


class LLMOutputInvalid(LLMError):
    """Output missing, truncated, not JSON, or failing schema validation."""

    code = "LLM_OUTPUT_INVALID"


# ---------------------------------------------------------------- data


@dataclass
class LLMRequest:
    messages: list[dict[str, str]]
    json_schema: dict[str, Any] | None = None
    schema_name: str = "output"
    max_output_tokens: int = 1200
    temperature: float = 0.2


@dataclass
class LLMUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    usage: LLMUsage
    latency_ms: int
    parsed: Any = None
    cached: bool = False
    attempts: list[str] = field(default_factory=list)


class LLMProvider(ABC):
    name: str = "abstract"

    @abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse: ...

    @abstractmethod
    def status(self) -> dict[str, Any]:
        """Configuration summary. MUST NOT contain secrets."""

    @property
    def cache_identity(self) -> str:
        return self.name


# ---------------------------------------------------------------- helpers

CHARS_PER_TOKEN = 3.5  # conservative for French administrative text


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def estimate_input_tokens(request: LLMRequest) -> int:
    total = sum(estimate_tokens(m.get("content", "")) + 4 for m in request.messages)
    if request.json_schema:
        total += estimate_tokens(json.dumps(request.json_schema))
    return total


def parse_json_output(text: str, *, provider: str, model: str) -> Any:
    if not text or not text.strip():
        raise LLMOutputInvalid("Model returned an empty response.", provider=provider, model=model)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMOutputInvalid(f"Model output is not valid JSON: {exc}", provider=provider, model=model) from exc
