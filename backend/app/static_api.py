"""The GrantPilot API for the static build: runs in the visitor's browser (Pyodide), no server.

Same paths, request validation and payloads as app/api/routes.py, dispatched without FastAPI. Cases live
in a SQLite file in the browser's own storage (IndexedDB), so nothing leaves the visitor's device. AI
answers are replayed for the fictional demo only (see app/llm/replay.py).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, NamedTuple

from pydantic import BaseModel, ValidationError
from sqlmodel import Session

from .api.schemas import Approve, CreateCase, CreateDemo, EditDraft, Override, UpdateProfile
from .api.views import catalogue_list, find_programme, profile_fields
from .cases.orchestrator import CaseError, Orchestrator
from .catalogue.store import load_programmes
from .config import BACKEND_DIR
from .db import init_db, make_engine
from .llm.cache import LLMCache
from .llm.replay import ReplayProvider
from .llm.service import LLMService

SEED = BACKEND_DIR / "demo" / "llm_cache_seed.json"
Handler = Callable[..., Any]


class StaticAPI:
    def __init__(self, data_dir: str | Path):
        data = Path(data_dir)
        data.mkdir(parents=True, exist_ok=True)
        self.engine = make_engine(f"sqlite:///{(data / 'grantpilot.db').as_posix()}")
        init_db(self.engine)
        cache = LLMCache(data / "llm_cache.sqlite")
        cache.seed(SEED)
        self.llm = LLMService(ReplayProvider(SEED), cache=cache)
        self.programmes = load_programmes()
        self._routes: list[_Route] = []
        add = self._add
        cid, did, rid = r"(?P<case_id>[^/]+)", r"(?P<draft_id>[^/]+)", r"(?P<rid>[^/]+)"
        add("GET", "/health", lambda: {"status": "ok", "programmes": len(self.programmes)}, orch=False)
        add("GET", "/llm/status", lambda: self.llm.provider.status(), orch=False)
        add("GET", "/config", self._config, orch=False)
        add("GET", "/catalogue", lambda: catalogue_list(self.programmes), orch=False)
        add("GET", r"/catalogue/(?P<pid>[^/]+)", self._programme, orch=False)
        add("POST", r"/catalogue/requirements/[^/]+/review", self._review_disabled, orch=False)
        add("GET", "/profile-fields", profile_fields, orch=False)
        add("POST", "/cases", lambda o, body: o.view(o.create_case(body.display_name, body.description,
                                                                   body.values).id), CreateCase, status=201)
        add("POST", "/cases/demo", lambda o, body: o.view(o.create_demo_case(as_of=body.as_of).id), CreateDemo,
            status=201)
        add("GET", f"/cases/{cid}", lambda o, case_id: o.view(case_id))
        add("PATCH", f"/cases/{cid}/profile", self._update_profile, UpdateProfile)
        add("POST", f"/cases/{cid}/qualitative", self._run_ai)
        add("POST", f"/cases/{cid}/assessments/{rid}/approve", self._approve, Approve)
        add("POST", f"/cases/{cid}/assessments/{rid}/override", self._override, Override)
        add("DELETE", f"/cases/{cid}/assessments/{rid}", self._reset)
        add("POST", f"/cases/{cid}/confirm", lambda o, case_id: {"confirmation": o.confirm(case_id),
                                                                 "case": o.view(case_id)})
        add("GET", f"/cases/{cid}/snapshot", lambda o, case_id: o.confirmed_snapshot(case_id))
        add("GET", f"/cases/{cid}/deliverables", lambda o, case_id: o.deliverables(case_id))
        add("POST", f"/cases/{cid}/drafts", lambda o, case_id: o.generate_draft(case_id), status=201)
        add("PATCH", f"/cases/{cid}/drafts/{did}",
            lambda o, case_id, draft_id, body: o.edit_draft(case_id, draft_id, body.title, body.paragraphs),
            EditDraft)
        add("POST", f"/cases/{cid}/drafts/{did}/approve",
            lambda o, case_id, draft_id: o.approve_draft(case_id, draft_id))
        add("DELETE", f"/cases/{cid}/drafts/{did}", lambda o, case_id, draft_id: o.delete_draft(case_id, draft_id),
            status=204)
        add("GET", f"/cases/{cid}/export\\.(?P<fmt>md|html|ics)", self._export, query=True)
        add("GET", f"/cases/{cid}/audit", lambda o, case_id: o.audit(case_id))
        add("DELETE", f"/cases/{cid}", lambda o, case_id: o.delete(case_id), status=204)

    def _add(self, method: str, pattern: str, fn: Handler, model: type[BaseModel] | None = None, *,
             orch: bool = True, status: int = 200, query: bool = False) -> None:
        self._routes.append(_Route(method, re.compile("^" + pattern + "$"), fn, model, orch, status, query))

    # ------------------------------------------------------------------ dispatch
    def handle(self, method: str, path: str, query: dict[str, str] | None = None, body: str | None = None) -> str:
        """Returns a JSON envelope: {"status": int, "json": ...} or, for exports, {"status": 200, "file": {...}}."""
        for route in self._routes:
            match = route.pattern.match(path)
            if route.method != method or not match:
                continue
            try:
                kwargs: dict[str, Any] = dict(match.groupdict())
                if route.model is not None:
                    kwargs["body"] = route.model.model_validate(json.loads(body) if body else {})
                if route.query:
                    kwargs["query"] = query or {}
                if not route.orch:
                    return self._ok(route.fn(**kwargs), route.status)
                with Session(self.engine) as session:
                    return self._ok(route.fn(Orchestrator(session, self.programmes, self.llm), **kwargs),
                                    route.status)
            except CaseError as exc:
                return json.dumps({"status": exc.http_status,
                                   "json": {"error": type(exc).__name__, "detail": str(exc)}})
            except ValidationError as exc:
                return json.dumps({"status": 422, "json": {"detail": [
                    {"msg": e["msg"], "loc": [str(x) for x in e["loc"]]} for e in exc.errors()]}})
            except _HTTPError as exc:
                return json.dumps({"status": exc.status, "json": {"detail": exc.detail}})
        return json.dumps({"status": 404, "json": {"detail": "Not Found"}})

    @staticmethod
    def _ok(result: Any, status: int) -> str:
        if isinstance(result, _File):
            return json.dumps({"status": 200, "file": result.__dict__})
        if status == 204 or result is None:
            return json.dumps({"status": 204, "json": None})
        if isinstance(result, BaseModel):
            result = result.model_dump(mode="json")
        return json.dumps({"status": status, "json": result}, default=str)

    # ------------------------------------------------------------------ handlers
    def _config(self) -> dict:
        return {"catalogue_review_enabled": False, "llm": self.llm.provider.status(), "public_demo": False,
                "retention_hours": None, "static_site": True}

    def _programme(self, pid: str) -> dict:
        if (p := find_programme(self.programmes, pid)) is None:
            raise _HTTPError(404, f"programme '{pid}' not found")
        return p.model_dump(mode="json")

    def _review_disabled(self) -> None:
        raise _HTTPError(403, "Catalogue review is not available in the static version.")

    @staticmethod
    def _update_profile(o: Orchestrator, case_id: str, body: UpdateProfile) -> dict:
        o.update_profile(case_id, body.values, body.description, body.display_name)
        return o.view(case_id)

    @staticmethod
    def _run_ai(o: Orchestrator, case_id: str) -> dict:
        run = o.run_ai(case_id)
        return {"run": {**run.model_dump(mode="json"), "calls": run.calls, "cache_hits": run.cache_hits,
                        "total_tokens": run.total_tokens}, "case": o.view(case_id)}

    @staticmethod
    def _approve(o: Orchestrator, case_id: str, rid: str, body: Approve) -> dict:
        o.approve(case_id, rid, body.note)
        return o.view(case_id)

    @staticmethod
    def _override(o: Orchestrator, case_id: str, rid: str, body: Override) -> dict:
        o.override(case_id, rid, body.status, body.note)
        return o.view(case_id)

    @staticmethod
    def _reset(o: Orchestrator, case_id: str, rid: str) -> dict:
        o.reset_assessment(case_id, rid)
        return o.view(case_id)

    @staticmethod
    def _export(o: Orchestrator, case_id: str, fmt: str, query: dict[str, str]) -> "_File":
        personal = str(query.get("personal", "false")).lower() == "true"
        content, media, name = o.export(case_id, fmt, include_personal=personal)
        return _File(content=content, media_type=media, filename=name)


class _Route(NamedTuple):
    method: str
    pattern: re.Pattern[str]
    fn: Handler
    model: type[BaseModel] | None
    orch: bool
    status: int
    query: bool


class _HTTPError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


class _File:
    def __init__(self, content: str, media_type: str, filename: str):
        self.content, self.media_type, self.filename = content, media_type, filename
