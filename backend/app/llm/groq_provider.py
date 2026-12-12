"""GroqCloud provider (Free plan, open-weight models via OpenAI-compatible API).

- Key is read from settings only; it is sent as a request header and never
  logged, cached, or included in errors.
- Fallback is limited to a second Groq open-weight model (same provider,
  same Free plan). There is no fallback to any other / paid provider.
"""
from __future__ import annotations

import time
from typing import Any, Callable

import httpx

from ..config import Settings
from .base import (
    LLMAccessDenied,
    LLMAuthError,
    LLMBadRequest,
    LLMError,
    LLMModelUnavailable,
    LLMNotConfigured,
    LLMOutputInvalid,
    LLMProvider,
    LLMRateLimited,
    LLMRequest,
    LLMRequestTooLarge,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
    LLMUsage,
    estimate_input_tokens,
    parse_json_output,
)
from .rate_limit import SlidingWindowLimiter

# Errors on which we try the fallback model. Auth / bad-request errors are not
# retried: a different model would fail the same way.
_FALLBACK_ON = (LLMRateLimited, LLMModelUnavailable, LLMUnavailable, LLMTimeout)
_MODEL_ERROR_CODES = {"model_not_found", "model_decommissioned", "model_not_active", "model_terminated"}
MAX_429_RETRIES = 2


class GroqProvider(LLMProvider):
    name = "groq"

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.settings = settings
        self._client = client or httpx.Client(
            base_url=settings.groq_base_url,
            timeout=httpx.Timeout(settings.llm_timeout_seconds, connect=10.0),
        )
        self._clock = clock
        self._sleep = sleep
        self._limiters: dict[str, SlidingWindowLimiter] = {}

    # ------------------------------------------------------------ public

    @property
    def models(self) -> list[str]:
        out = [self.settings.groq_model]
        fb = self.settings.groq_fallback_model
        if fb and fb not in out:
            out.append(fb)
        return out

    @property
    def cache_identity(self) -> str:
        return f"groq:{'|'.join(self.models)}"

    def status(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "configured": bool(self.settings.groq_api_key),
            "plan": "free",
            "primary_model": self.settings.groq_model,
            "fallback_model": self.settings.groq_fallback_model,
            "limits_per_model": {"tpm": self.settings.groq_tpm_limit, "rpm": self.settings.groq_rpm_limit},
            "max_input_tokens": self.settings.llm_max_input_tokens,
        }

    def complete(self, request: LLMRequest) -> LLMResponse:
        if not self.settings.groq_api_key:
            raise LLMNotConfigured(
                "GROQ_API_KEY is not set in backend/.env. Set it, or use LLM_PROVIDER=ollama or none.",
                provider=self.name,
            )
        input_tokens = estimate_input_tokens(request)
        if input_tokens > self.settings.llm_max_input_tokens:
            raise LLMRequestTooLarge(
                f"Prompt is ~{input_tokens} tokens; the limit is {self.settings.llm_max_input_tokens}. "
                "Send fewer requirements or shorter evidence snippets.",
                provider=self.name,
            )

        attempts: list[str] = []
        last_error: LLMError | None = None
        for model in self.models:
            try:
                response = self._complete_with_model(model, request, input_tokens, attempts)
                response.attempts = attempts + [f"{model}:ok"]
                return response
            except _FALLBACK_ON as exc:
                attempts.append(f"{model}:{exc.code}")
                last_error = exc
        assert last_error is not None
        last_error.message = f"{last_error.message} (attempts: {', '.join(attempts)})"
        raise last_error

    # ------------------------------------------------------------ internals

    def _limiter(self, model: str) -> SlidingWindowLimiter:
        if model not in self._limiters:
            self._limiters[model] = SlidingWindowLimiter(
                self.settings.groq_tpm_limit, self.settings.groq_rpm_limit, clock=self._clock, sleep=self._sleep
            )
        return self._limiters[model]

    def _payload(self, model: str, request: LLMRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_completion_tokens": request.max_output_tokens,
        }
        if model.startswith("openai/gpt-oss") and self.settings.groq_reasoning_effort:
            payload["reasoning_effort"] = self.settings.groq_reasoning_effort
        if request.json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": request.schema_name, "strict": True, "schema": request.json_schema},
            }
        return payload

    def _complete_with_model(
        self, model: str, request: LLMRequest, input_tokens: int, attempts: list[str]
    ) -> LLMResponse:
        limiter = self._limiter(model)
        reserve = input_tokens + request.max_output_tokens
        max_wait = float(self.settings.llm_max_rate_limit_wait_seconds)
        kw = {"provider": self.name, "model": model}

        for attempt in range(MAX_429_RETRIES + 1):
            reservation = limiter.acquire(reserve, max_wait=max_wait)
            started = self._clock()
            try:
                resp = self._client.post(
                    "/chat/completions",
                    json=self._payload(model, request),
                    headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                )
            except httpx.TimeoutException as exc:
                raise LLMTimeout(f"Groq did not respond within {self.settings.llm_timeout_seconds}s.", **kw) from exc
            except httpx.TransportError as exc:
                raise LLMUnavailable(f"Could not reach Groq: {type(exc).__name__}.", **kw) from exc
            latency_ms = int((self._clock() - started) * 1000)

            if resp.status_code == 429:
                retry_after = _retry_after(resp)
                limiter.block_for(retry_after)
                if retry_after <= max_wait and attempt < MAX_429_RETRIES:
                    attempts.append(f"{model}:429-wait-{retry_after:.0f}s")
                    self._sleep(retry_after)
                    continue
                raise LLMRateLimited(
                    f"Groq rate limit reached ({_error_message(resp)}).", retry_after=retry_after, **kw
                )
            if resp.status_code == 401 or (resp.status_code == 403 and "network" not in _error_message(resp).lower()):
                raise LLMAuthError("Groq rejected the API key (check GROQ_API_KEY in backend/.env).", **kw)
            if resp.status_code == 403:
                # Network/region-level block (e.g. VPN, hotspot or unsupported region), not a key problem.
                raise LLMAccessDenied(
                    f"Groq denied access from this network ({_error_message(resp)}). "
                    "Switch network or disable VPN; the API key itself is not the issue.", **kw)
            if resp.status_code == 413:
                raise LLMRequestTooLarge(f"Groq: request too large ({_error_message(resp)}).", **kw)
            if resp.status_code == 404 or (
                resp.status_code == 400 and _error_code(resp) in _MODEL_ERROR_CODES
            ):
                raise LLMModelUnavailable(f"Model '{model}' is unavailable: {_error_message(resp)}.", **kw)
            if resp.status_code == 400 and _error_code(resp) == "json_validate_failed":
                raise LLMOutputInvalid(f"Model output failed schema validation: {_error_message(resp)}.", **kw)
            if resp.status_code >= 500:
                raise LLMUnavailable(f"Groq server error {resp.status_code}.", **kw)
            if resp.status_code >= 400:
                raise LLMBadRequest(f"Groq error {resp.status_code}: {_error_message(resp)}.", **kw)

            return self._parse_success(resp, model, request, reservation, limiter, latency_ms)

        raise LLMRateLimited("Groq rate limit: retries exhausted.", **kw)  # pragma: no cover

    def _parse_success(self, resp, model, request, reservation, limiter, latency_ms) -> LLMResponse:
        kw = {"provider": self.name, "model": model}
        try:
            data = resp.json()
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError) as exc:
            raise LLMOutputInvalid("Unexpected response format from Groq.", **kw) from exc

        u = data.get("usage") or {}
        usage = LLMUsage(
            prompt_tokens=int(u.get("prompt_tokens", 0)),
            completion_tokens=int(u.get("completion_tokens", 0)),
            total_tokens=int(u.get("total_tokens", 0)),
        )
        if usage.total_tokens:
            limiter.commit(reservation, usage.total_tokens)

        if choice.get("finish_reason") == "length":
            raise LLMOutputInvalid(
                f"Output truncated at max_output_tokens={request.max_output_tokens}.", **kw
            )
        parsed = parse_json_output(text, **kw) if request.json_schema is not None else None
        return LLMResponse(
            text=text, provider=self.name, model=data.get("model", model),
            usage=usage, latency_ms=latency_ms, parsed=parsed,
        )


def _retry_after(resp: httpx.Response) -> float:
    raw = resp.headers.get("retry-after")
    try:
        return max(1.0, float(raw)) if raw else 10.0
    except ValueError:
        return 10.0


def _error_body(resp: httpx.Response) -> dict[str, Any]:
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        return err if isinstance(err, dict) else {}
    except ValueError:
        return {}


def _error_code(resp: httpx.Response) -> str:
    return str(_error_body(resp).get("code") or "")


def _error_message(resp: httpx.Response) -> str:
    return str(_error_body(resp).get("message") or resp.reason_phrase or "unknown error")[:300]
