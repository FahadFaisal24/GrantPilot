"""LLM layer tests. No network: Groq/Ollama are simulated with httpx.MockTransport."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from app.config import Settings
from app.llm import DisabledProvider, build_provider
from app.llm.base import (
    LLMAuthError,
    LLMModelUnavailable,
    LLMNotConfigured,
    LLMOutputInvalid,
    LLMRateLimited,
    LLMRequest,
    LLMRequestTooLarge,
)
from app.llm.cache import LLMCache
from app.llm.groq_provider import GroqProvider
from app.llm.ollama_provider import OllamaProvider
from app.llm.rate_limit import SlidingWindowLimiter
from app.llm.service import LLMService, strict_json_schema

FAKE_KEY = "gsk_test_SECRET_do_not_leak"
PRIMARY, FALLBACK = "openai/gpt-oss-120b", "openai/gpt-oss-20b"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def settings(**overrides) -> Settings:
    base = Settings(groq_api_key=FAKE_KEY, groq_model=PRIMARY, groq_fallback_model=FALLBACK)
    return replace(base, **overrides)


def ok_body(model: str, content: dict | str, finish: str = "stop") -> dict:
    text = content if isinstance(content, str) else json.dumps(content)
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    }


def groq(handler, s: Settings | None = None) -> tuple[GroqProvider, FakeClock, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    clock = FakeClock()
    client = httpx.Client(base_url="https://api.groq.test/openai/v1", transport=httpx.MockTransport(wrapped))
    return GroqProvider(s or settings(), client=client, clock=clock, sleep=clock.sleep), clock, seen


def req(schema: bool = True) -> LLMRequest:
    return LLMRequest(
        messages=[{"role": "user", "content": "Extrais la date d'immatriculation."}],
        json_schema={"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"],
                     "additionalProperties": False} if schema else None,
    )


def model_of(r: httpx.Request) -> str:
    return json.loads(r.content)["model"]


# ------------------------------------------------------------------ groq


def test_success_parses_json_usage_and_sends_strict_schema():
    provider, _, seen = groq(lambda r: httpx.Response(200, json=ok_body(model_of(r), {"x": "2025-03-01"})))
    res = provider.complete(req())
    assert res.parsed == {"x": "2025-03-01"}
    assert res.model == PRIMARY and res.usage.total_tokens == 150
    body = json.loads(seen[0].content)
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["reasoning_effort"] == "low"
    assert seen[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_missing_key_raises_not_configured_without_network():
    provider, _, seen = groq(lambda r: httpx.Response(200), settings(groq_api_key=None))
    with pytest.raises(LLMNotConfigured):
        provider.complete(req())
    assert seen == []


def test_429_honours_retry_after_then_succeeds():
    calls = {"n": 0}

    def handler(r):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"message": "TPM"}})
        return httpx.Response(200, json=ok_body(model_of(r), {"x": "a"}))

    provider, clock, _ = groq(handler)
    res = provider.complete(req())
    assert res.parsed == {"x": "a"} and res.model == PRIMARY
    assert 7 in clock.slept
    assert any("429-wait-7s" in a for a in res.attempts)


def test_429_too_long_falls_back_to_second_open_weight_model():
    def handler(r):
        if model_of(r) == PRIMARY:
            return httpx.Response(429, headers={"retry-after": "3600"}, json={"error": {"message": "TPD"}})
        return httpx.Response(200, json=ok_body(FALLBACK, {"x": "b"}))

    provider, _, seen = groq(handler)
    res = provider.complete(req())
    assert res.model == FALLBACK
    assert [model_of(r) for r in seen] == [PRIMARY, FALLBACK]


def test_both_models_rate_limited_raises_explicit_error():
    provider, _, _ = groq(lambda r: httpx.Response(429, headers={"retry-after": "3600"}, json={}))
    with pytest.raises(LLMRateLimited) as exc:
        provider.complete(req())
    assert exc.value.retry_after == 3600
    assert PRIMARY in exc.value.message and FALLBACK in exc.value.message


def test_auth_error_does_not_fall_back_and_does_not_leak_key():
    provider, _, seen = groq(lambda r: httpx.Response(401, json={"error": {"message": "Invalid API Key"}}))
    with pytest.raises(LLMAuthError) as exc:
        provider.complete(req())
    assert len(seen) == 1
    assert FAKE_KEY not in str(exc.value) and FAKE_KEY not in json.dumps(exc.value.to_dict())


def test_network_block_403_is_not_reported_as_bad_key():
    provider, _, seen = groq(lambda r: httpx.Response(
        403, json={"error": {"message": "Access denied. Please check your network settings."}}))
    with pytest.raises(Exception) as exc:
        provider.complete(req())
    assert exc.value.code == "LLM_ACCESS_DENIED" and len(seen) == 1
    assert "key itself is not the issue" in exc.value.message


def test_decommissioned_model_falls_back():
    def handler(r):
        if model_of(r) == PRIMARY:
            return httpx.Response(400, json={"error": {"code": "model_decommissioned", "message": "gone"}})
        return httpx.Response(200, json=ok_body(FALLBACK, {"x": "c"}))

    provider, _, _ = groq(handler)
    assert provider.complete(req()).model == FALLBACK


def test_no_fallback_configured_raises_model_unavailable():
    provider, _, _ = groq(lambda r: httpx.Response(404, json={"error": {"message": "not found"}}),
                          settings(groq_fallback_model=None))
    with pytest.raises(LLMModelUnavailable):
        provider.complete(req())


def test_timeout_falls_back_then_reports_timeout():
    def handler(r):
        raise httpx.ReadTimeout("slow", request=r)

    provider, _, seen = groq(handler)
    with pytest.raises(Exception) as exc:
        provider.complete(req())
    assert exc.value.code == "LLM_TIMEOUT"
    assert len(seen) == 2


def test_truncated_or_invalid_json_is_reported():
    provider, _, _ = groq(lambda r: httpx.Response(200, json=ok_body(PRIMARY, '{"x": "a"', finish="length")))
    with pytest.raises(LLMOutputInvalid):
        provider.complete(req())
    provider, _, _ = groq(lambda r: httpx.Response(200, json=ok_body(PRIMARY, "not json")))
    with pytest.raises(LLMOutputInvalid):
        provider.complete(req())


def test_server_side_schema_validation_failure():
    provider, _, _ = groq(lambda r: httpx.Response(400, json={"error": {"code": "json_validate_failed", "message": "x"}}))
    with pytest.raises(LLMOutputInvalid):
        provider.complete(req())


def test_oversized_prompt_rejected_before_network():
    provider, _, seen = groq(lambda r: httpx.Response(200), settings(llm_max_input_tokens=50))
    big = LLMRequest(messages=[{"role": "user", "content": "x" * 5000}])
    with pytest.raises(LLMRequestTooLarge):
        provider.complete(big)
    assert seen == []


def test_status_never_contains_key():
    provider, _, _ = groq(lambda r: httpx.Response(200))
    status = provider.status()
    assert status["configured"] is True and status["plan"] == "free"
    assert FAKE_KEY not in json.dumps(status)
    assert FAKE_KEY not in repr(settings())


# ------------------------------------------------------------------ limiter


def test_limiter_waits_when_tpm_window_full():
    clock = FakeClock()
    lim = SlidingWindowLimiter(tpm=8000, rpm=30, clock=clock, sleep=clock.sleep)
    lim.acquire(7000, max_wait=65)
    clock.now += 10
    lim.acquire(2000, max_wait=65)  # must wait until first entry expires (50s)
    assert clock.slept == [50]


def test_limiter_refuses_wait_beyond_max_and_oversized_requests():
    clock = FakeClock()
    lim = SlidingWindowLimiter(tpm=8000, rpm=30, clock=clock, sleep=clock.sleep)
    lim.acquire(7000, max_wait=65)
    with pytest.raises(LLMRateLimited):
        lim.acquire(7000, max_wait=5)
    with pytest.raises(LLMRequestTooLarge):
        lim.acquire(9000, max_wait=65)


def test_limiter_commit_frees_overestimated_tokens():
    clock = FakeClock()
    lim = SlidingWindowLimiter(tpm=8000, rpm=30, clock=clock, sleep=clock.sleep)
    r = lim.acquire(7000, max_wait=65)
    lim.commit(r, 1000)
    lim.acquire(6000, max_wait=65)
    assert clock.slept == []


# ------------------------------------------------------------------ service / cache


class Extract(BaseModel):
    title: str
    registration_date: str | None
    employees: int


def test_strict_schema_keeps_fields_named_title_and_requires_all():
    schema = strict_json_schema(Extract)
    assert set(schema["properties"]) == {"title", "registration_date", "employees"}
    assert schema["required"] == ["title", "registration_date", "employees"]
    assert schema["additionalProperties"] is False


def test_service_validates_caches_and_logs(tmp_path: Path):
    calls = {"n": 0}

    def handler(r):
        calls["n"] += 1
        return httpx.Response(200, json=ok_body(PRIMARY, {"title": "Lumora", "registration_date": None, "employees": 4}))

    provider, _, _ = groq(handler)
    log = tmp_path / "calls.jsonl"
    svc = LLMService(provider, cache=LLMCache(tmp_path / "c.sqlite"), call_log=log)
    msgs = [{"role": "user", "content": "profil"}]
    out, res = svc.complete_structured(msgs, Extract, purpose="profile_extraction")
    out2, res2 = svc.complete_structured(msgs, Extract, purpose="profile_extraction")
    assert out == out2 and out.employees == 4
    assert calls["n"] == 1 and res2.cached is True
    lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [line["cached"] for line in lines] == [False, True]
    assert FAKE_KEY not in log.read_text(encoding="utf-8")


def test_service_rejects_output_not_matching_model(tmp_path: Path):
    provider, _, _ = groq(lambda r: httpx.Response(200, json=ok_body(PRIMARY, {"title": "x"})))
    svc = LLMService(provider)
    with pytest.raises(LLMOutputInvalid):
        svc.complete_structured([{"role": "user", "content": "p"}], Extract, purpose="t")


def test_errors_are_logged(tmp_path: Path):
    provider, _, _ = groq(lambda r: httpx.Response(401, json={}))
    log = tmp_path / "calls.jsonl"
    with pytest.raises(LLMAuthError):
        LLMService(provider, call_log=log).complete(req(), purpose="t")
    assert json.loads(log.read_text(encoding="utf-8"))["error"]["code"] == "LLM_AUTH_FAILED"


# ------------------------------------------------------------------ other providers


def test_disabled_provider_and_factory():
    assert isinstance(build_provider(settings(llm_provider="none")), DisabledProvider)
    with pytest.raises(LLMNotConfigured):
        DisabledProvider().complete(req())
    with pytest.raises(ValueError):
        build_provider(settings(llm_provider="paid-thing"))


def test_ollama_unreachable_and_missing_model():
    def down(r):
        raise httpx.ConnectError("refused", request=r)

    client = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(down))
    with pytest.raises(Exception) as exc:
        OllamaProvider(settings(llm_provider="ollama"), client=client).complete(req())
    assert exc.value.code == "LLM_UNAVAILABLE"

    client = httpx.Client(base_url="http://ollama.test",
                          transport=httpx.MockTransport(lambda r: httpx.Response(404, text="model not found")))
    with pytest.raises(LLMModelUnavailable) as exc2:
        OllamaProvider(settings(llm_provider="ollama"), client=client).complete(req())
    assert "ollama pull" in exc2.value.message
