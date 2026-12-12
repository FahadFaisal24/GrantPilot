"""The committed demo cache seed makes the fictional demo's AI assessment free on a fresh server."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.config import BACKEND_DIR, Settings
from app.db import init_db, make_engine
from app.factory import create_app
from app.llm import build_service
from app.llm.base import LLMNotConfigured, LLMProvider, LLMRequest, LLMResponse
from app.llm.cache import LLMCache
from app.llm.service import LLMService

SEED = BACKEND_DIR / "demo" / "llm_cache_seed.json"


class RefusingGroq(LLMProvider):
    """Same cache identity as the deployed provider; any real call fails the test."""
    name = "groq"

    def __init__(self):
        self.calls = 0

    @property
    def cache_identity(self) -> str:
        return json.loads(SEED.read_text(encoding="utf-8"))["provider_identity"]

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        raise LLMNotConfigured("no network in tests", provider=self.name)

    def status(self):
        return {"provider": "groq", "configured": True}


def test_seed_matches_the_deployed_provider_identity():
    s = Settings()
    assert json.loads(SEED.read_text(encoding="utf-8"))["provider_identity"] == \
        f"groq:{s.groq_model}|{s.groq_fallback_model}"


@pytest.mark.parametrize("edits", [{}, {"rd_expense_ratio": 0.22, "founder_obtained_acre_for_this_company": True}],
                         ids=["as_opened", "walkthrough"])
def test_seeded_demo_runs_the_ai_assessment_with_zero_provider_calls(tmp_path, edits):
    cache = LLMCache(tmp_path / "cache.sqlite")
    assert cache.seed(SEED) == 5
    assert cache.seed(SEED) == 0                      # idempotent
    provider = RefusingGroq()
    engine = make_engine("sqlite://")
    init_db(engine)
    c = TestClient(create_app(Settings(llm_provider="none"), llm=LLMService(provider, cache=cache), engine=engine))
    case = c.post("/api/cases/demo", json={}).json()
    if edits:
        assert c.patch(f"/api/cases/{case['id']}/profile", json={"values": edits}).status_code == 200
    body = c.post(f"/api/cases/{case['id']}/qualitative").json()
    assert provider.calls == 0
    assert body["run"]["calls"] == 0 and body["run"]["total_tokens"] == 0 and body["run"]["cache_hits"] == 5
    assert body["case"]["state"] == "awaiting_review"     # still provisional: the human checkpoint applies


def test_build_service_seeds_only_when_configured(tmp_path):
    base = dict(llm_provider="none", llm_cache_path=tmp_path / "c.sqlite", llm_call_log_path=tmp_path / "l.jsonl")
    build_service(Settings(**base))
    assert LLMCache(tmp_path / "c.sqlite").get_raw(json.loads(SEED.read_text("utf-8"))["entries"][0]["key"]) is None
    build_service(Settings(**base, llm_cache_seed_path=SEED))
    assert LLMCache(tmp_path / "c.sqlite").get_raw(json.loads(SEED.read_text("utf-8"))["entries"][0]["key"])
