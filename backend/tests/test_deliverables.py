"""Phase 6: ranking, key dates/.ics, meeting brief, AI drafts, dossier export.
In-memory SQLite + stub LLM; no network."""
from __future__ import annotations

import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient

from app.catalogue.store import load_programmes
from app.config import Settings
from app.db import init_db, make_engine
from app.deliverables.dates import KeyDateItem, key_dates, to_ics
from app.deliverables.drafter import SYSTEM_PROMPT as DRAFT_PROMPT, check_draft
from app.factory import create_app
from app.llm.base import LLMProvider, LLMRateLimited, LLMRequest, LLMResponse, LLMUsage
from app.llm.service import LLMService

AS_OF = "2026-12-12"


class Stub(LLMProvider):
    name = "stub"

    def __init__(self, draft=None, fail=False):
        self.draft = draft
        self.fail = fail
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self.fail:
            raise LLMRateLimited("busy", retry_after=20, provider="stub")
        assert request.messages[0]["content"] == DRAFT_PROMPT
        body = self.draft or {"title": "Présentation du projet", "paragraphs": [
            {"text": "Lumora Health Labs développe une plateforme logicielle.", "fact_keys": []},
            {"text": "L'équipe compte 4 personnes, à Lyon, avec un prototype au niveau 4.", "fact_keys": ["employees", "project_trl"]}],
            "missing_information": ["Amount of funding needed"]}
        return LLMResponse(text=json.dumps(body), provider="stub", model="stub-model",
                           usage=LLMUsage(300, 200, 500), latency_ms=1, parsed=body)

    def status(self):
        return {"provider": "stub", "configured": True}


def make(stub=None):
    e = make_engine("sqlite://")
    init_db(e)
    return TestClient(create_app(Settings(llm_provider="none"), llm=LLMService(stub or Stub()), engine=e))


def confirmed_demo(c, extra=None):
    cid = c.post("/api/cases/demo", json={"as_of": AS_OF}).json()["id"]
    c.patch(f"/api/cases/{cid}/profile", json={"values": {
        "rd_expense_ratio": 0.22, "founder_obtained_acre_for_this_company": True, **(extra or {})}})
    assert c.post(f"/api/cases/{cid}/confirm").status_code == 200
    return cid


# ------------------------------------------------------------- gate

def test_everything_requires_confirmation():
    c = make()
    cid = c.post("/api/cases/demo", json={"as_of": AS_OF}).json()["id"]
    for method, path in [("get", "deliverables"), ("post", "drafts"), ("get", "export.md"),
                         ("get", "export.html"), ("get", "export.ics")]:
        r = getattr(c, method)(f"/api/cases/{cid}/{path}")
        assert r.status_code == 409, path


# ------------------------------------------------------------- ranking + brief

def test_ranking_and_brief_on_demo():
    c = make()
    cid = confirmed_demo(c)
    d = c.get(f"/api/cases/{cid}/deliverables").json()
    b = d["brief"]
    ranks = {r["programme_id"]: r for r in b["ranking"]}
    assert [r["rank"] for r in b["ranking"]] == list(range(1, 12))
    assert ranks["jei"]["tier"] == 1 and ranks["eic_accelerator"]["tier"] == 5
    assert max(r["rank"] for r in b["ranking"] if r["tier"] == 1) < min(r["rank"] for r in b["ranking"] if r["tier"] > 1)
    assert "not by amount" in b["ranking_note"]
    assert {p["programme_id"] for p in b["not_pursued"]} == {"eic_accelerator", "bourse_french_tech", "bourse_french_tech_emergence"}
    jei = next(p for p in b["discuss"] if p["programme_id"] == "jei")
    assert any("rescrit" in x for x in jei["next_steps"])
    assert any(f["value"] == "22%" and f["provenance"] == "declared" for f in b["facts"])


# ------------------------------------------------------------- dates + ics

def _snapshot(c, cid):
    return c.get(f"/api/cases/{cid}/snapshot").json()


def test_key_dates_only_quoted_or_derived():
    c = make()
    cid = confirmed_demo(c)
    items = key_dates(_snapshot(c, cid), load_programmes())
    labels = {(i.programme_id, i.date) for i in items}
    assert ("cii", "2027-12-31") in labels                 # quoted scheme end, CII in play
    assert not any(i.programme_id == "jei" for i in items)  # only relevant to companies not yet created
    assert not any(i.kind == "derived_deadline" for i in items)  # ACRE window ended in 2025
    assert all(i.quote_fr for i in items)


def test_derived_acre_window_when_still_open():
    c = make()
    reg = (dt.date.fromisoformat(AS_OF) - dt.timedelta(days=10)).isoformat()
    cid = confirmed_demo(c, {"company_registration_date": reg, "founder_obtained_acre_for_this_company": None})
    items = key_dates(_snapshot(c, cid), load_programmes())
    acre = [i for i in items if i.kind == "derived_deadline" and i.programme_id == "acre"]
    assert len(acre) == 1 and acre[0].date == (dt.date.fromisoformat(reg) + dt.timedelta(days=60)).isoformat()
    assert "+ 60 days" in acre[0].basis and "60 jours" in acre[0].quote_fr


def test_ics_is_valid_rfc5545():
    item = KeyDateItem(date="2027-12-31", programme_id="cii", programme_name="CII", kind="scheme_end",
                       label="CII; end, of scheme " + "x" * 120, quote_fr="s'applique jusqu'au 31 décembre 2027",
                       source_url="https://example.test/a", basis="quoted")
    ics = to_ics([item], "Démo", now=dt.datetime(2026, 12, 12, tzinfo=dt.timezone.utc))
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "\n" not in ics.replace("\r\n", "")
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "DTSTART;VALUE=DATE:20271231" in ics and "DTEND;VALUE=DATE:20280101" in ics
    unfolded = ics.replace("\r\n ", "")
    assert "SUMMARY:CII\; end\\, of scheme" in unfolded and "TRIGGER:-P14D" in unfolded


def test_ics_export_endpoint():
    c = make()
    cid = confirmed_demo(c)
    r = c.get(f"/api/cases/{cid}/export.ics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    assert "attachment" in r.headers["content-disposition"] and r.text.count("BEGIN:VEVENT") == 1


# ------------------------------------------------------------- AI drafts

def test_draft_checks_flag_invented_numbers_and_claims():
    c = make()
    snap = _snapshot(c, confirmed_demo(c))
    checks = check_draft(["Nous sommes le leader du marché avec 500 000 utilisateurs.",
                          "Créée en 2025, l'équipe de 4 personnes vise 3 ans."],
                         [[], ["employees", "founder_age"]], snap)
    kinds = [(x.paragraph, x.kind, x.detail) for x in checks]
    assert any(k == "unsupported_number" and "500000" in d for _, k, d in kinds)
    assert any(k == "risky_wording" and "leader" in d for _, k, d in kinds)
    assert any(k == "unknown_fact_key" and "founder_age" in d for _, k, d in kinds)
    assert not any(p == 1 and k == "unsupported_number" and ("2025" in d or "'4'" in d) for p, k, d in kinds)


def test_number_check_has_no_false_positives_on_real_facts():
    """Regression: '22 %' (ratio 0.22) and '14 mars' (2025-03-14) were flagged in the live run."""
    c = make()
    snap = _snapshot(c, confirmed_demo(c))
    ok = ["Les dépenses de R&D représentent 22 % des dépenses.",
          "Immatriculée le 14 mars 2025, avec un chiffre d'affaires de 80 000 €.",
          "Une équipe de 4 personnes, TRL 4, en 2026.", "Un chiffre d'affaires de 80000 euros."]
    assert [x for x in check_draft(ok, [[]] * len(ok), snap) if x.kind == "unsupported_number"] == []
    bad = check_draft(["Nous visons 1 500 000 € et 37 hôpitaux."], [[]], snap)
    assert {x.detail.split("'")[1] for x in bad if x.kind == "unsupported_number"} == {"1500000", "37"}


def test_eligibility_claims_are_flagged():
    """Regression: the live draft wrote 'ce qui la rend éligible aux dispositifs...'."""
    c = make()
    snap = _snapshot(c, confirmed_demo(c))
    checks = check_draft(["Ce qui la rend éligible aux dispositifs nationaux."], [[]], snap)
    assert any(x.kind == "risky_wording" and "éligible" in x.detail for x in checks)
    assert "Never state or imply that the company is eligible" in DRAFT_PROMPT


def test_draft_prompt_excludes_founder_personal_data():
    stub = Stub()
    c = make(stub)
    cid = confirmed_demo(c)
    c.post(f"/api/cases/{cid}/drafts")
    sent = json.dumps(stub.requests[0].messages, ensure_ascii=False)
    assert "<project_description>" in sent and "employees" in sent
    for private in ("founder_age", "founder_receives_are", "founder_had_acre", "founder_obtained_acre"):
        assert private not in sent


def test_draft_lifecycle_and_export():
    c = make(Stub(draft={"title": "Présentation", "paragraphs": [
        {"text": "Nous sommes le leader avec 500 clients.", "fact_keys": []}], "missing_information": []}))
    cid = confirmed_demo(c)
    d = c.post(f"/api/cases/{cid}/drafts").json()
    assert d["status"] == "provisional" and len(d["checks"]) >= 2
    md = c.get(f"/api/cases/{cid}/export.md").text
    assert "500 clients" not in md and "1 draft(s) not included" in md      # provisional never exported

    e = c.patch(f"/api/cases/{cid}/drafts/{d['id']}", json={
        "title": "Présentation du projet", "paragraphs": ["Lumora développe une plateforme logicielle à Lyon."]}).json()
    assert e["edited"] and e["checks"] == [] and e["ai_paragraphs"] == d["ai_paragraphs"]
    a = c.post(f"/api/cases/{cid}/drafts/{d['id']}/approve").json()
    assert a["status"] == "approved"
    assert c.post(f"/api/cases/{cid}/drafts/{d['id']}/approve").status_code == 409
    md = c.get(f"/api/cases/{cid}/export.md").text
    assert "plateforme logicielle à Lyon" in md and "edited and approved by the founder" in md

    # re-opening and re-confirming makes the draft stale and excludes it
    c.patch(f"/api/cases/{cid}/profile", json={"values": {"employees": 5}})
    c.post(f"/api/cases/{cid}/confirm")
    dl = c.get(f"/api/cases/{cid}/deliverables").json()
    assert dl["drafts"][0]["stale"] is True
    assert "plateforme logicielle à Lyon" not in c.get(f"/api/cases/{cid}/export.md").text
    assert c.post(f"/api/cases/{cid}/drafts/{d['id']}/approve").status_code == 409

    audit = c.get(f"/api/cases/{cid}/audit").json()
    acts = [x["action"] for x in audit["events"]]
    assert {"draft_generated", "draft_edited", "draft_approved", "export_generated"} <= set(acts)
    assert audit["chain_valid"]
    gen = next(x for x in audit["events"] if x["action"] == "draft_generated")["detail"]
    assert gen["calls"] == 1 and gen["total_tokens"] == 500


def test_draft_llm_failure_is_503_and_audited():
    c = make(Stub(fail=True))
    cid = confirmed_demo(c)
    r = c.post(f"/api/cases/{cid}/drafts")
    assert r.status_code == 503 and "LLM_RATE_LIMITED" in r.json()["detail"]
    acts = [x["action"] for x in c.get(f"/api/cases/{cid}/audit").json()["events"]]
    assert "draft_failed" in acts
    assert c.get(f"/api/cases/{cid}/export.md").status_code == 200   # exports work without AI


# ------------------------------------------------------------- dossier

def test_html_export_escapes_founder_text_and_cites_sources():
    c = make()
    cid = c.post("/api/cases/demo", json={"as_of": AS_OF}).json()["id"]
    c.patch(f"/api/cases/{cid}/profile", json={"display_name": "<script>alert(1)</script> Labs"})
    c.post(f"/api/cases/{cid}/confirm")
    r = c.get(f"/api/cases/{cid}/export.html?download=false")
    assert r.status_code == 200 and "inline" in r.headers["content-disposition"]
    assert "<script>alert(1)</script>" not in r.text and "&lt;script&gt;" in r.text
    assert "service-public" in r.text.lower() and "Fictional demo data" in r.text
    assert "not legal, tax or financial advice" in r.text


def test_delete_case_removes_drafts():
    from sqlmodel import Session, select
    from app.cases.models import Draft
    e = make_engine("sqlite://")
    init_db(e)
    c = TestClient(create_app(Settings(llm_provider="none"), llm=LLMService(Stub()), engine=e))
    cid = confirmed_demo(c)
    c.post(f"/api/cases/{cid}/drafts")
    c.delete(f"/api/cases/{cid}")
    with Session(e) as s:
        assert s.exec(select(Draft)).all() == []


def test_export_omits_founder_personal_situation_by_default():
    c = make()
    cid = confirmed_demo(c)
    md = c.get(f"/api/cases/{cid}/export.md").text
    assert "Founder age" not in md and "founder_age = 27" not in md and "founder_receives_are" not in md
    assert "personal situation is omitted" in md and "Headcount: **4**" in md
    full = c.get(f"/api/cases/{cid}/export.md?personal=true").text
    assert "Founder age (years): **27**" in full and "founder_age = 27" in full
    ev = [e for e in c.get(f"/api/cases/{cid}/audit").json()["events"] if e["action"] == "export_generated"]
    assert [e["detail"]["include_personal"] for e in ev] == [False, True]
