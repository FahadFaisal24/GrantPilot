"""REST endpoints for the review UI. Every mutation goes through the
Orchestrator, which writes the audit trail."""
from __future__ import annotations

from typing import Any, Callable, Iterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..catalogue.schemas import FIELD_SPECS, OPERATORS_BY_TYPE, Programme
from ..cases.orchestrator import Orchestrator
from ..llm.service import LLMService
from .guard import AIGuard


class CreateCase(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=20000)
    values: dict[str, Any] = {}


class CreateDemo(BaseModel):
    as_of: Optional[str] = None


class UpdateProfile(BaseModel):
    values: dict[str, Any] = {}
    description: Optional[str] = Field(default=None, max_length=20000)
    display_name: Optional[str] = Field(default=None, max_length=200)


class Approve(BaseModel):
    note: Optional[str] = Field(default=None, max_length=1000)


class RuleReview(BaseModel):
    status: str
    note: Optional[str] = Field(default=None, max_length=1000)


class EditDraft(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    paragraphs: list[str] = Field(min_length=1, max_length=20)


class Override(BaseModel):
    status: str
    note: str = Field(min_length=1, max_length=1000)


def build_router(get_session: Callable[[], Iterator[Session]], programmes: list[Programme],
                 llm: LLMService, *, catalogue_review_enabled: bool = False,
                 reload_programmes: Callable[[], list[Programme]] | None = None,
                 set_rule_status: Callable[..., tuple[str, str]] | None = None,
                 public_demo: bool = False, retention_hours: int = 24,
                 ai_guard: AIGuard | None = None) -> APIRouter:
    router = APIRouter(prefix="/api")
    guard = ai_guard or AIGuard()

    @router.get("/config")
    def config() -> dict:
        """What the UI may offer. No secrets."""
        return {"catalogue_review_enabled": catalogue_review_enabled,
                "llm": {**llm.provider.status(), **llm.budget_status()},
                "public_demo": public_demo, "retention_hours": retention_hours if public_demo else None}

    @router.post("/catalogue/requirements/{requirement_id}/review")
    def review_rule(requirement_id: str, body: RuleReview) -> dict:
        if not catalogue_review_enabled or set_rule_status is None or reload_programmes is None:
            raise HTTPException(403, "Catalogue review is disabled on this server (CATALOGUE_REVIEW_ENABLED=false).")
        from ..catalogue.review import ReviewError
        try:
            before, after = set_rule_status(requirement_id, body.status, body.note, via="api")
        except ReviewError as exc:
            raise HTTPException(422, str(exc)) from exc
        programmes[:] = reload_programmes()   # shared list: cases see the change immediately
        pid = requirement_id.split(".", 1)[0]
        prog = next(p for p in programmes if p.id == pid)
        return {"before": before, "after": after, "programme": prog.model_dump(mode="json")}

    def orch(session: Session = Depends(get_session)) -> Orchestrator:
        return Orchestrator(session, programmes, llm, retention_hours=retention_hours if public_demo else None)

    # ---------------------------------------------------------- catalogue
    @router.get("/catalogue")
    def catalogue() -> list[dict]:
        return [{
            "id": p.id, "name": p.name, "funding_type": p.funding_type, "summary_en": p.summary_en,
            "benefit_en": p.benefit_en, "availability": p.availability,
            "verification_state": p.verification_state, "review_status": p.review_status,
            "requirements": len(p.requirements),
            "validated_requirements": sum(r.review_status == "validated" for r in p.requirements),
            "sources": [{"url": s.url, "authority": s.authority, "retrieved_at": s.retrieved_at,
                         "available": s.available} for s in p.sources],
            "known_limitations": p.known_limitations,
        } for p in programmes]

    @router.get("/catalogue/{programme_id}")
    def programme(programme_id: str) -> dict:
        for p in programmes:
            if p.id == programme_id:
                return p.model_dump(mode="json")
        raise HTTPException(404, f"programme '{programme_id}' not found")

    @router.get("/profile-fields")
    def profile_fields() -> list[dict]:
        return [{"name": n, "type": t, "min": lo, "max": hi, "description": d, "operators": OPERATORS_BY_TYPE[t]}
                for n, (t, lo, hi, d) in FIELD_SPECS.items()]

    # ---------------------------------------------------------- cases
    @router.post("/cases", status_code=201)
    def create(body: CreateCase, o: Orchestrator = Depends(orch)) -> dict:
        return o.view(o.create_case(body.display_name, body.description, body.values).id)

    @router.post("/cases/demo", status_code=201)
    def create_demo(body: CreateDemo | None = None, o: Orchestrator = Depends(orch)) -> dict:
        return o.view(o.create_demo_case(as_of=body.as_of if body else None).id)

    @router.get("/cases/{case_id}")
    def get_case(case_id: str, o: Orchestrator = Depends(orch)) -> dict:
        return o.view(case_id)

    @router.patch("/cases/{case_id}/profile")
    def update_profile(case_id: str, body: UpdateProfile, o: Orchestrator = Depends(orch)) -> dict:
        o.update_profile(case_id, body.values, body.description, body.display_name)
        return o.view(case_id)

    @router.post("/cases/{case_id}/qualitative")
    def run_ai(case_id: str, _: None = Depends(guard), o: Orchestrator = Depends(orch)) -> dict:
        run = o.run_ai(case_id)
        return {"run": {**run.model_dump(mode="json"), "calls": run.calls, "cache_hits": run.cache_hits,
                        "total_tokens": run.total_tokens},
                "case": o.view(case_id)}

    @router.post("/cases/{case_id}/assessments/{requirement_id}/approve")
    def approve(case_id: str, requirement_id: str, body: Approve | None = None,
                o: Orchestrator = Depends(orch)) -> dict:
        o.approve(case_id, requirement_id, body.note if body else None)
        return o.view(case_id)

    @router.post("/cases/{case_id}/assessments/{requirement_id}/override")
    def override(case_id: str, requirement_id: str, body: Override, o: Orchestrator = Depends(orch)) -> dict:
        o.override(case_id, requirement_id, body.status, body.note)
        return o.view(case_id)

    @router.delete("/cases/{case_id}/assessments/{requirement_id}")
    def reset(case_id: str, requirement_id: str, o: Orchestrator = Depends(orch)) -> dict:
        o.reset_assessment(case_id, requirement_id)
        return o.view(case_id)

    @router.post("/cases/{case_id}/confirm")
    def confirm(case_id: str, o: Orchestrator = Depends(orch)) -> dict:
        return {"confirmation": o.confirm(case_id), "case": o.view(case_id)}

    @router.get("/cases/{case_id}/snapshot")
    def snapshot(case_id: str, o: Orchestrator = Depends(orch)) -> dict:
        return o.confirmed_snapshot(case_id)

    # ---------------------------------------------------------- deliverables (confirmed results only)
    @router.get("/cases/{case_id}/deliverables")
    def deliverables(case_id: str, o: Orchestrator = Depends(orch)) -> dict:
        return o.deliverables(case_id)

    @router.post("/cases/{case_id}/drafts", status_code=201)
    def new_draft(case_id: str, _: None = Depends(guard), o: Orchestrator = Depends(orch)) -> dict:
        return o.generate_draft(case_id)

    @router.patch("/cases/{case_id}/drafts/{draft_id}")
    def edit_draft(case_id: str, draft_id: str, body: EditDraft, o: Orchestrator = Depends(orch)) -> dict:
        return o.edit_draft(case_id, draft_id, body.title, body.paragraphs)

    @router.post("/cases/{case_id}/drafts/{draft_id}/approve")
    def approve_draft(case_id: str, draft_id: str, o: Orchestrator = Depends(orch)) -> dict:
        return o.approve_draft(case_id, draft_id)

    @router.delete("/cases/{case_id}/drafts/{draft_id}", status_code=204)
    def delete_draft(case_id: str, draft_id: str, o: Orchestrator = Depends(orch)) -> None:
        o.delete_draft(case_id, draft_id)

    @router.get("/cases/{case_id}/export.{fmt}")
    def export(case_id: str, fmt: str, download: bool = True, personal: bool = False,
               o: Orchestrator = Depends(orch)) -> Response:
        content, media, name = o.export(case_id, fmt, include_personal=personal)
        disposition = "attachment" if download else "inline"
        return Response(content=content.encode("utf-8"), media_type=f"{media}; charset=utf-8",
                        headers={"Content-Disposition": f'{disposition}; filename="{name}"',
                                 "X-Content-Type-Options": "nosniff"})

    @router.get("/cases/{case_id}/audit")
    def audit(case_id: str, o: Orchestrator = Depends(orch)) -> dict:
        return o.audit(case_id)

    @router.delete("/cases/{case_id}", status_code=204)
    def delete(case_id: str, o: Orchestrator = Depends(orch)) -> None:
        o.delete(case_id)

    return router
