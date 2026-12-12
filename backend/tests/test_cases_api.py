"""Orchestrator + REST API: persistence, audit chain, human gate.
In-memory SQLite, stub LLM; no network."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.db import init_db, make_engine
from app.factory import create_app
from app.llm.base import LLMProvider, LLMRateLimited, LLMRequest, LLMResponse, LLMUsage
from app.llm.service import LLMService

AS_OF = "2026-12-09"


class Stub(LLMProvider):
    """Answers every criterion 'supported' with a quote taken from the description."""
    name = "stub"

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = 0

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.fail:
            raise LLMRateLimited("busy", retry_after=10, provider="stub")
        user = request.messages[1]["content"]
        ids = [line.split(": ", 1)[1] for line in user.splitlines() if line.startswith("requirement_id: ")]
        desc = user.split("<project_description>\n", 1)[1].split("\n</project_description>")[0]
        quote = desc.split(".")[0]
        body = {"assessments": [{"requirement_id": i, "verdict": "supported", "evidence_quotes": [quote],
                                 "reasoning": "stub"} for i in ids]}
        return LLMResponse(text=json.dumps(body), provider="stub", model="stub-model",
                           usage=LLMUsage(100, 50, 150), latency_ms=1, parsed=body)

    def status(self):
        return {"provider": "stub", "configured": True}


@pytest.fixture
def stub():
    return Stub()


@pytest.fixture
def engine():
    e = make_engine("sqlite://")
    init_db(e)
    return e


@pytest.fixture
def client(stub, engine):
    app = create_app(Settings(llm_provider="none"), llm=LLMService(stub), engine=engine)
    return TestClient(app)


def demo(client):
    r = client.post("/api/cases/demo", json={"as_of": AS_OF})
    assert r.status_code == 201
    return r.json()


def outcome(case, pid):
    return next(a for a in case["results"] if a["programme_id"] == pid)["outcome"]


# ------------------------------------------------------------- basics

def test_health_catalogue_and_fields(client):
    assert client.get("/api/health").json()["programmes"] == 11
    cat = client.get("/api/catalogue").json()
    assert {p["id"] for p in cat} >= {"jei", "acre", "bourse_french_tech"}
    assert client.get("/api/catalogue/jei").json()["requirements"]
    assert client.get("/api/catalogue/nope").status_code == 404
    fields = {f["name"]: f for f in client.get("/api/profile-fields").json()}
    assert fields["rd_expense_ratio"]["max"] == 1


def test_llm_status_never_exposes_key(engine, tmp_path):
    s = Settings(llm_provider="groq", groq_api_key="gsk_SECRET_test_value", llm_cache_enabled=False,
                 llm_call_log_path=tmp_path / "calls.jsonl")
    app = create_app(s, engine=engine)
    body = TestClient(app).get("/api/llm/status").text
    assert "gsk_SECRET" not in body


def test_demo_case_is_deterministic_without_llm(client, stub):
    case = demo(client)
    assert case["state"] == "ready_to_confirm" and case["profile"]["synthetic"] is True
    assert outcome(case, "jei") == "INFO_MISSING" and outcome(case, "eic_accelerator") == "NOT_ELIGIBLE"
    assert outcome(case, "cii") == "NEEDS_ASSESSMENT"
    assert stub.calls == 0
    again = client.get(f"/api/cases/{case['id']}").json()
    assert again["results"] == case["results"]


def test_validation_errors(client):
    assert client.post("/api/cases", json={"display_name": "x", "values": {"rd_expense_ratio": 20}}).status_code == 422
    assert client.post("/api/cases", json={"display_name": "x", "values": {"bogus": 1}}).status_code == 422
    cid = demo(client)["id"]
    assert client.patch(f"/api/cases/{cid}/profile", json={"values": {"employees": "many"}}).status_code == 422
    assert client.get("/api/cases/unknown").status_code == 404


# ------------------------------------------------------------- full checkpoint workflow

def test_full_workflow_with_gate_and_audit(client, stub):
    cid = demo(client)["id"]

    # 1. founder corrects facts -> deterministic results update, provenance recorded
    case = client.patch(f"/api/cases/{cid}/profile", json={"values": {
        "rd_expense_ratio": 0.22, "founder_obtained_acre_for_this_company": True}}).json()
    assert outcome(case, "jei") == "PRELIMINARY_MATCH"
    assert case["profile"]["values"]["rd_expense_ratio"]["provenance"] == "founder_declared"

    # 2. AI run -> provisional, gate closed
    r = client.post(f"/api/cases/{cid}/qualitative").json()
    assert r["run"]["calls"] >= 1 and r["run"]["total_tokens"] > 0
    case = r["case"]
    assert case["state"] == "awaiting_review" and case["pending_review"]
    assert outcome(case, "cii") == "AWAITING_REVIEW"
    gate = client.post(f"/api/cases/{cid}/confirm")
    assert gate.status_code == 409 and "still need your review" in gate.json()["detail"]
    assert client.get(f"/api/cases/{cid}/snapshot").status_code == 409

    # 3. founder reviews every item: approve all but one, override that one
    pending = case["pending_review"]
    for rid in pending[1:]:
        assert client.post(f"/api/cases/{cid}/assessments/{rid}/approve", json={"note": "ok"}).status_code == 200
    bad = client.post(f"/api/cases/{cid}/assessments/{pending[0]}/override", json={"status": "NOT_MET", "note": " "})
    assert bad.status_code == 422
    case = client.post(f"/api/cases/{cid}/assessments/{pending[0]}/override",
                       json={"status": "NOT_MET", "note": "Not true for us"}).json()
    assert case["state"] == "ready_to_confirm"
    assert case["assessments"][pending[0]]["ai_status"] == "MET"

    # 4. confirm -> snapshot available and integrity-checked
    conf = client.post(f"/api/cases/{cid}/confirm").json()
    assert conf["case"]["state"] == "confirmed"
    snap = client.get(f"/api/cases/{cid}/snapshot").json()
    assert snap["results"]["jei"]["outcome"] == "PRELIMINARY_MATCH" and snap["as_of"] == AS_OF
    assert client.post(f"/api/cases/{cid}/confirm").status_code == 409

    # 5. a later edit re-opens the gate
    case = client.patch(f"/api/cases/{cid}/profile", json={"values": {"employees": 5}}).json()
    assert case["state"] == "ready_to_confirm" and case["confirmed_at"] is None
    assert client.get(f"/api/cases/{cid}/snapshot").status_code == 409

    # 6. audit trail: complete, ordered, chain valid, no secrets / no description text
    audit = client.get(f"/api/cases/{cid}/audit").json()
    actions = [e["action"] for e in audit["events"]]
    assert actions[0] == "case_created" and "ai_assessment_run" in actions
    assert actions.count("assessment_approved") == len(pending) - 1
    assert {"assessment_overridden", "results_confirmed", "confirmation_invalidated"} <= set(actions)
    assert audit["chain_valid"] is True
    assert "hospital discharge letters" not in json.dumps(audit)


def test_approve_requires_pending_and_reset_reopens(client):
    cid = demo(client)["id"]
    assert client.post(f"/api/cases/{cid}/assessments/cii.new_product/approve").status_code == 409
    case = client.post(f"/api/cases/{cid}/qualitative").json()["case"]
    rid = case["pending_review"][0]
    client.post(f"/api/cases/{cid}/assessments/{rid}/approve")
    case = client.delete(f"/api/cases/{cid}/assessments/{rid}").json()
    assert rid not in case["assessments"]
    assert client.delete(f"/api/cases/{cid}/assessments/{rid}").status_code == 409
    assert client.post(f"/api/cases/{cid}/assessments/jei.rd_ratio_20/override",
                       json={"status": "MET", "note": "x"}).status_code == 422   # deterministic rule


def test_description_change_invalidates_ai_and_decisions(client, stub):
    cid = demo(client)["id"]
    case = client.post(f"/api/cases/{cid}/qualitative").json()["case"]
    rid = case["pending_review"][0]
    client.post(f"/api/cases/{cid}/assessments/{rid}/approve")
    case = client.patch(f"/api/cases/{cid}/profile", json={"description": "A completely new description of us."}).json()
    assert case["assessments"] == {} and case["pending_review"] == []
    assert outcome(case, "cii") == "NEEDS_ASSESSMENT"
    actions = [e["action"] for e in client.get(f"/api/cases/{cid}/audit").json()["events"]]
    assert "assessments_invalidated" in actions
    calls = stub.calls
    client.post(f"/api/cases/{cid}/qualitative")
    assert stub.calls > calls  # new description -> new calls, not cached results


def test_llm_failure_is_reported_not_raised(engine):
    app = create_app(Settings(llm_provider="none"), llm=LLMService(Stub(fail=True)), engine=engine)
    c = TestClient(app)
    cid = demo(c)["id"]
    r = c.post(f"/api/cases/{cid}/qualitative")
    assert r.status_code == 200
    assert all(p["status"] in ("error", "skipped") for p in r.json()["run"]["programmes"])
    assert r.json()["case"]["state"] == "ready_to_confirm"
    assert c.post(f"/api/cases/{cid}/confirm").status_code == 200   # no-LLM path can still be confirmed


def test_no_llm_mode(engine, tmp_path):
    # Own call log: tests must never write to the real usage log in backend/data/.
    app = create_app(Settings(llm_provider="none", llm_cache_enabled=False,
                              llm_call_log_path=tmp_path / "calls.jsonl"), engine=engine)
    c = TestClient(app)
    cid = demo(c)["id"]
    run = c.post(f"/api/cases/{cid}/qualitative").json()["run"]
    assert run["provider"] == "none" and run["calls"] == 0


def test_tampering_breaks_audit_chain(client, engine):
    from app.cases.models import AuditEvent
    cid = demo(client)["id"]
    client.patch(f"/api/cases/{cid}/profile", json={"values": {"employees": 6}})
    with Session(engine) as s:
        ev = s.get(AuditEvent, 2)
        ev.detail_json = ev.detail_json.replace("6", "9")
        s.add(ev)
        s.commit()
    audit = client.get(f"/api/cases/{cid}/audit").json()
    assert audit["chain_valid"] is False and audit["broken_at_seq"] == 2


def test_delete_removes_case_and_audit(client, engine):
    from sqlmodel import select
    from app.cases.models import AuditEvent
    cid = demo(client)["id"]
    assert client.delete(f"/api/cases/{cid}").status_code == 204
    assert client.get(f"/api/cases/{cid}").status_code == 404
    with Session(engine) as s:
        assert s.exec(select(AuditEvent).where(AuditEvent.case_id == cid)).all() == []


# ------------------------------------------------------------- catalogue review via API

def _catalogue_copy(tmp_path):
    import shutil
    from app.catalogue.store import PROGRAMMES_DIR
    d = tmp_path / "programmes"
    shutil.copytree(PROGRAMMES_DIR, d)
    return d


def test_rule_review_disabled_by_default(client):
    assert client.get("/api/config").json()["catalogue_review_enabled"] is False
    r = client.post("/api/catalogue/requirements/jei.sme_headcount/review", json={"status": "validated"})
    assert r.status_code == 403


def test_rule_review_updates_catalogue_and_cases(tmp_path, engine, stub):
    from functools import partial
    from app.catalogue.review import set_status
    from app.catalogue.store import load_programmes
    d, log = _catalogue_copy(tmp_path), tmp_path / "log.jsonl"
    app = create_app(Settings(llm_provider="none", catalogue_review_enabled=True), llm=LLMService(stub),
                     engine=engine, programmes=load_programmes(d), reload_programmes=partial(load_programmes, d),
                     set_rule_status=partial(set_status, prog_dir=d, log=log))
    c = TestClient(app)
    cid = demo(c)["id"]
    c.patch(f"/api/cases/{cid}/profile", json={"values": {"rd_expense_ratio": 0.22}})
    c.post(f"/api/cases/{cid}/confirm")
    r = c.post("/api/catalogue/requirements/jei.sme_headcount/review", json={"status": "validated", "note": "checked"})
    assert r.status_code == 200 and r.json()["after"] == "validated"
    assert c.post("/api/catalogue/requirements/jei.rd_ratio_20/review", json={"status": "rejected"}).status_code == 422
    c.post("/api/catalogue/requirements/eic_accelerator.trl_6_plus/review", json={"status": "rejected", "note": "test"})
    case = c.get(f"/api/cases/{cid}").json()
    assert case["catalogue_changed_since_confirmation"] is True
    assert outcome(case, "eic_accelerator") != "NOT_ELIGIBLE"      # rejected rule no longer applies
    entries = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert entries[0]["via"] == "api" and entries[0]["reviewer"]


def test_public_demo_mode_purges_old_cases(engine, stub):
    from sqlmodel import Session
    from app.cases.models import Case
    app = create_app(Settings(llm_provider="none", public_demo=True, public_demo_retention_hours=24, serve_web=False),
                     llm=LLMService(stub), engine=engine)
    c = TestClient(app)
    cfg = c.get("/api/config").json()
    assert cfg["public_demo"] is True and cfg["retention_hours"] == 24
    old = demo(c)["id"]
    with Session(engine) as s:
        case = s.get(Case, old)
        case.updated_at = "2000-01-01T00:00:00+00:00"
        s.add(case)
        s.commit()
    fresh = demo(c)["id"]                       # creating a case purges expired ones
    assert c.get(f"/api/cases/{old}").status_code == 404
    assert c.get(f"/api/cases/{fresh}").status_code == 200


def test_serves_built_ui_when_present(engine, stub):
    from app.config import BACKEND_DIR
    dist = BACKEND_DIR.parent / "web" / "dist" / "index.html"
    if not dist.exists():
        pytest.skip("web/dist not built")
    c = TestClient(create_app(Settings(llm_provider="none"), llm=LLMService(stub), engine=engine))
    assert "<div id=\"root\">" in c.get("/").text
    assert c.get("/api/health").json()["status"] == "ok"     # API still wins over the static mount
    import re
    js = re.search(r'/assets/[^"]+\.js', c.get("/").text).group(0)
    assert c.get(js).headers["content-type"].startswith("text/javascript")  # regression: Windows served text/plain
