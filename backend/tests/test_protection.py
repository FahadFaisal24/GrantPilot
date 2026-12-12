"""Public-deployment abuse protection: daily token budget, per-client limit, concurrency cap."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.guard import AIGuard
from app.cases.orchestrator import TooManyRequests
from app.config import Settings
from app.db import init_db, make_engine
from app.factory import create_app
from app.llm.base import LLMBudgetExceeded, LLMRequest
from app.llm.cache import LLMCache
from app.llm.service import LLMService

from test_cases_api import AS_OF, Stub


def req(text: str = "hello", max_out: int = 100) -> LLMRequest:
    user = "<project_description>\n" + text + ". More.\n</project_description>"
    return LLMRequest(messages=[{"role": "system", "content": "s"}, {"role": "user", "content": user}],
                      max_output_tokens=max_out)


# ------------------------------------------------------------- daily token budget

def test_budget_stops_calls_before_the_limit_and_cache_hits_stay_free(tmp_path):
    stub = Stub()
    svc = LLMService(stub, cache=LLMCache(tmp_path / "c.sqlite"), call_log=tmp_path / "log.jsonl",
                     daily_token_budget=400)
    svc.complete(req("a"))                    # 150 tokens spent
    svc.complete(req("b"))                    # 300 spent
    with pytest.raises(LLMBudgetExceeded):    # 300 + estimate(~105) > 400: refused, nothing sent
        svc.complete(req("c"))
    assert stub.calls == 2
    assert svc.complete(req("a")).cached      # cache hit: allowed, costs nothing
    assert svc.budget_status() == {"daily_token_budget": 400, "used_today": 300, "remaining_today": 100}
    log = [json.loads(x) for x in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert log[2]["error"]["code"] == "LLM_DAILY_BUDGET_REACHED"


def test_budget_survives_a_restart_via_the_call_log(tmp_path):
    log = tmp_path / "log.jsonl"
    today = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = [{"ts": today, "total_tokens": 900, "cached": False},
            {"ts": today, "total_tokens": 5000, "cached": True},          # cache hit: not counted
            {"ts": "2000-01-01T00:00:00+00:00", "total_tokens": 5000}]    # another day: not counted
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    svc = LLMService(Stub(), call_log=log, daily_token_budget=1000)
    assert svc.budget_status()["used_today"] == 900
    with pytest.raises(LLMBudgetExceeded):
        svc.complete(req())


def test_no_budget_means_no_limit():
    svc = LLMService(Stub(), daily_token_budget=0)
    for i in range(5):
        svc.complete(req(str(i)))
    assert svc.budget_status() == {"daily_token_budget": None}


def test_budget_exhaustion_reaches_the_ui_as_an_unavailable_ai_step():
    engine = make_engine("sqlite://")
    init_db(engine)
    app = create_app(Settings(llm_provider="none"), llm=LLMService(Stub(), daily_token_budget=10), engine=engine)
    c = TestClient(app)
    case = c.post("/api/cases/demo", json={"as_of": AS_OF}).json()
    run = c.post(f"/api/cases/{case['id']}/qualitative").json()["run"]
    assert run["calls"] == 0 and run["total_tokens"] == 0
    assert any("LLM_DAILY_BUDGET_REACHED" in json.dumps(p) for p in run["programmes"])
    assert c.get("/api/llm/status").json()["daily_token_budget"] == 10
    assert c.get("/api/config").json()["llm"]["remaining_today"] == 10


# ------------------------------------------------------------- per-client limit and concurrency

def fake_request(ip: str = "1.2.3.4", xff: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "headers": headers, "client": (ip, 1234)})


def run(guard: AIGuard, request: Request) -> None:
    gen = guard(request)
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)


def test_per_client_limit_is_rolling_and_per_client():
    now = [0.0]
    g = AIGuard(per_client_per_hour=2, clock=lambda: now[0])
    run(g, fake_request("1.1.1.1"))
    run(g, fake_request("1.1.1.1"))
    with pytest.raises(TooManyRequests):
        run(g, fake_request("1.1.1.1"))
    run(g, fake_request("2.2.2.2"))           # another client is not affected
    now[0] = 3601.0
    run(g, fake_request("1.1.1.1"))           # window rolled over


def test_proxy_header_used_only_when_trusted():
    assert AIGuard(trust_proxy_headers=False).client_key(fake_request("10.0.0.1", "9.9.9.9")) == "10.0.0.1"
    assert AIGuard(trust_proxy_headers=True).client_key(fake_request("10.0.0.1", "9.9.9.9, 10.0.0.1")) == "9.9.9.9"


def test_concurrency_cap_refuses_instead_of_queueing():
    g = AIGuard(max_concurrent=1)
    first = g(fake_request())
    next(first)                                 # one request in flight
    with pytest.raises(TooManyRequests):
        next(g(fake_request("5.5.5.5")))
    with pytest.raises(StopIteration):
        next(first)                             # finished
    run(g, fake_request("5.5.5.5"))


def test_api_returns_429_after_the_per_client_limit():
    engine = make_engine("sqlite://")
    init_db(engine)
    settings = Settings(llm_provider="none", ai_requests_per_client_per_hour=1)
    c = TestClient(create_app(settings, llm=LLMService(Stub()), engine=engine))
    case = c.post("/api/cases/demo", json={"as_of": AS_OF}).json()
    assert c.post(f"/api/cases/{case['id']}/qualitative").status_code == 200
    r = c.post(f"/api/cases/{case['id']}/qualitative")
    assert r.status_code == 429 and "limit" in r.json()["detail"]
    assert c.post(f"/api/cases/{case['id']}/drafts").status_code == 429   # shared AI allowance
    assert c.get(f"/api/cases/{case['id']}").status_code == 200           # non-AI routes unaffected


def test_guard_is_thread_safe():
    g = AIGuard(per_client_per_hour=50)
    errors: list[Exception] = []

    def worker():
        try:
            run(g, fake_request())
        except TooManyRequests as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(80)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(errors) == 30
