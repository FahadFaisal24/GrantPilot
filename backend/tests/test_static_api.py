"""The in-browser API (app/static_api.py) behaves like the FastAPI server for everything the UI uses."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import init_db, make_engine
from app.factory import create_app
from app.llm.replay import NOT_AVAILABLE
from app.static_api import StaticAPI

WALKTHROUGH = {"rd_expense_ratio": 0.22, "founder_obtained_acre_for_this_company": True}


@pytest.fixture
def api(tmp_path):
    return StaticAPI(tmp_path / "data")


def call(api, method, path, body=None, query=None):
    r = json.loads(api.handle(method, path, query, json.dumps(body) if body is not None else None))
    return r["status"], r.get("json", r.get("file"))


def test_full_demo_walkthrough_with_replayed_ai(api):
    st, case = call(api, "POST", "/cases/demo", {})
    assert st == 201 and case["profile"]["synthetic"]
    cid = case["id"]
    st, case = call(api, "PATCH", f"/cases/{cid}/profile", {"values": WALKTHROUGH})
    assert st == 200
    st, body = call(api, "POST", f"/cases/{cid}/qualitative")
    assert st == 200 and body["run"]["calls"] == 0 and body["run"]["cache_hits"] == 5
    case = body["case"]
    assert case["state"] == "awaiting_review"
    for rid in case["pending_review"]:
        assert call(api, "POST", f"/cases/{cid}/assessments/{rid}/approve", {})[0] == 200
    st, conf = call(api, "POST", f"/cases/{cid}/confirm")
    assert st == 200 and conf["case"]["state"] == "confirmed"
    st, d = call(api, "GET", f"/cases/{cid}/deliverables")
    assert st == 200 and d["brief"]
    st, f = call(api, "GET", f"/cases/{cid}/export.html", query={"personal": "false"})
    assert st == 200 and f["media_type"] == "text/html" and f["filename"].endswith(".html")
    assert "<html" in f["content"].lower()
    st, f = call(api, "GET", f"/cases/{cid}/export.ics")
    assert st == 200 and f["content"].startswith("BEGIN:VCALENDAR")
    st, audit = call(api, "GET", f"/cases/{cid}/audit")
    assert st == 200 and audit["events"]


def test_cases_persist_across_restarts_of_the_engine(tmp_path):
    a = StaticAPI(tmp_path / "data")
    cid = call(a, "POST", "/cases/demo", {})[1]["id"]
    b = StaticAPI(tmp_path / "data")          # e.g. the visitor reloads the page
    assert call(b, "GET", f"/cases/{cid}")[0] == 200


def test_ai_for_a_custom_description_is_reported_unavailable_not_invented(api):
    st, case = call(api, "POST", "/cases", {"display_name": "Mine", "description": "We build robots in Lille."})
    st, body = call(api, "POST", f"/cases/{case['id']}/qualitative")
    assert st == 200 and body["run"]["calls"] == 0 and body["run"]["cache_hits"] == 0
    assert NOT_AVAILABLE[:40] in json.dumps(body["run"])
    assert body["case"]["pending_review"] == []      # no verdict was produced


def test_errors_match_the_server_shapes(api):
    assert call(api, "GET", "/cases/nope") == (404, {"error": "CaseNotFound", "detail": "case 'nope' not found"})
    st, body = call(api, "POST", "/cases", {"display_name": ""})
    assert st == 422 and body["detail"][0]["msg"]
    cid = call(api, "POST", "/cases/demo", {})[1]["id"]
    assert call(api, "GET", f"/cases/{cid}/deliverables")[0] == 409          # gate: not confirmed
    assert call(api, "POST", "/catalogue/requirements/jei.x/review", {"status": "validated"})[0] == 403
    assert call(api, "GET", "/no/such/path")[0] == 404
    assert call(api, "DELETE", f"/cases/{cid}")[0] == 204
    assert call(api, "GET", f"/cases/{cid}")[0] == 404


def test_read_endpoints_match_the_fastapi_server(api):
    engine = make_engine("sqlite://")
    init_db(engine)
    server = TestClient(create_app(Settings(llm_provider="none"), engine=engine))
    for path in ("/catalogue", "/catalogue/jei", "/profile-fields"):
        assert call(api, "GET", path) == (200, server.get("/api" + path).json()), path
    config = call(api, "GET", "/config")[1]
    assert config["static_site"] is True and config["catalogue_review_enabled"] is False
    assert config["llm"]["mode"] == "replay" and "key" not in json.dumps(config).lower()
    s_case = server.post("/api/cases/demo", json={}).json()
    b_case = call(api, "POST", "/cases/demo", {})[1]
    assert set(s_case) == set(b_case)
    assert [r["outcome"] for r in s_case["results"]] == [r["outcome"] for r in b_case["results"]]
