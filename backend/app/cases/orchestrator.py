"""Orchestrator: the only place that changes a case.

Workflow (state is derived from the data, never set by hand):

  awaiting_review   provisional AI assessments exist that the founder has
                    not approved / overridden / reset
  ready_to_confirm  nothing awaits review; the founder can confirm
  confirmed         the founder confirmed the results; a frozen snapshot is
                    stored. This is the human gate: later phases (drafts,
                    exports) only use the confirmed snapshot.

Every change appends a hash-chained audit event. Any change after
confirmation re-opens the case (confirmation_invalidated).

The deterministic engine runs on every read; the AI assessor only runs when
the founder asks for it, and its output stays provisional.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from sqlmodel import Session, select

from ..assessor.qualitative import AssessorRun, assess_qualitative
from ..catalogue.schemas import FIELD_SPECS, Programme
from ..eligibility import checkpoint
from ..eligibility.engine import ProgrammeAssessment, QualitativeAssessment, assess_all, description_hash
from ..eligibility.profile import FounderProfile, ProfileValue, coerce
from ..llm import DisabledProvider
from ..llm.service import LLMService
from .models import AuditEvent, Case, Draft

State = Literal["awaiting_review", "ready_to_confirm", "confirmed"]
DEMO_PROFILE = Path(__file__).resolve().parents[2] / "demo" / "lumora_profile.json"
GENESIS = "0" * 64


class CaseError(Exception):
    http_status = 400


class CaseNotFound(CaseError):
    http_status = 404


class InvalidAction(CaseError):
    http_status = 409


class InvalidInput(CaseError):
    http_status = 422


class LLMStepFailed(CaseError):
    """An optional AI step could not run (provider off, rate-limited, blocked...)."""
    http_status = 503


class TooManyRequests(CaseError):
    """Public-demo abuse protection: AI request limit or concurrency cap reached."""
    http_status = 429


class GateClosed(CaseError):
    """Raised when an action needs the founder's confirmation first."""
    http_status = 409


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _sha(obj: Any) -> str:
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def catalogue_fingerprint(programmes: list[Programme]) -> str:
    return _sha([p.model_dump(mode="json") for p in programmes])


class Orchestrator:
    def __init__(self, session: Session, programmes: list[Programme], llm: LLMService | None = None,
                 today: dt.date | None = None, retention_hours: int | None = None):
        self.session = session
        self.programmes = programmes
        self.llm = llm or LLMService(DisabledProvider())
        self.today = today
        self.retention_hours = retention_hours  # public demo only: auto-delete old cases

    # ------------------------------------------------------------ helpers
    def _get(self, case_id: str) -> Case:
        case = self.session.get(Case, case_id)
        if case is None:
            raise CaseNotFound(f"case '{case_id}' not found")
        return case

    @staticmethod
    def _profile(case: Case) -> FounderProfile:
        return FounderProfile.model_validate_json(case.profile_json)

    @staticmethod
    def _assessments(case: Case) -> dict[str, QualitativeAssessment]:
        return {k: QualitativeAssessment.model_validate(v) for k, v in json.loads(case.assessments_json).items()}

    def _as_of(self, case: Case) -> dt.date:
        if case.as_of:
            return dt.date.fromisoformat(case.as_of)
        return self.today or dt.date.today()

    def _audit(self, case_id: str, actor: str, action: str, detail: dict[str, Any]) -> AuditEvent:
        last = self.session.exec(select(AuditEvent).where(AuditEvent.case_id == case_id)
                                 .order_by(AuditEvent.seq.desc())).first()  # type: ignore[union-attr]
        seq, prev = (last.seq + 1, last.hash) if last else (1, GENESIS)
        ts = _now()
        body = {"case_id": case_id, "seq": seq, "ts": ts, "actor": actor, "action": action,
                "detail": detail, "prev_hash": prev}
        ev = AuditEvent(case_id=case_id, seq=seq, ts=ts, actor=actor, action=action,
                        detail_json=_canon(detail), prev_hash=prev, hash=_sha(body))
        self.session.add(ev)
        return ev

    def _save(self, case: Case, profile: FounderProfile | None = None,
              assessments: dict[str, QualitativeAssessment] | None = None, reason: str | None = None) -> None:
        if profile is not None:
            case.profile_json = profile.model_dump_json()
        if assessments is not None:
            case.assessments_json = _canon({k: v.model_dump(mode="json") for k, v in assessments.items()})
        if case.confirmed_at and reason:
            self._audit(case.id, "system", "confirmation_invalidated", {"reason": reason})
            case.confirmed_at = case.confirmed_snapshot_json = case.confirmed_snapshot_sha256 = None
        case.updated_at = _now()
        self.session.add(case)
        self.session.commit()
        self.session.refresh(case)

    # ------------------------------------------------------------ create / read
    def purge_expired(self) -> int:
        """Public demo: delete cases (with drafts and audit trail) not updated within the retention period."""
        if not self.retention_hours:
            return 0
        cutoff = (datetime.now(timezone.utc) - dt.timedelta(hours=self.retention_hours)).isoformat(timespec="seconds")
        old = self.session.exec(select(Case).where(Case.updated_at < cutoff)).all()
        for case in old:
            self.delete(case.id)
        return len(old)

    def create_case(self, display_name: str, description: str = "", values: dict[str, Any] | None = None,
                    synthetic: bool = False, as_of: str | None = None) -> Case:
        self.purge_expired()
        try:
            profile = FounderProfile(
                profile_id=str(uuid.uuid4()), display_name=display_name.strip() or "Untitled",
                description=description.strip(), synthetic=synthetic,
                values={k: ProfileValue(value=v) for k, v in (values or {}).items() if v is not None})
            if as_of:
                dt.date.fromisoformat(as_of)
        except ValueError as exc:
            raise InvalidInput(str(exc)) from exc
        now = _now()
        case = Case(id=profile.profile_id, created_at=now, updated_at=now,
                    profile_json=profile.model_dump_json(), as_of=as_of)
        self.session.add(case)
        self._audit(case.id, "founder", "case_created", {
            "fields": sorted(profile.values), "description_sha256": description_hash(profile.description),
            "synthetic": synthetic, "as_of": as_of})
        self.session.commit()
        self.session.refresh(case)
        return case

    def create_demo_case(self, as_of: str | None = None) -> Case:
        raw = json.loads(DEMO_PROFILE.read_text(encoding="utf-8"))
        values = {k: v["value"] for k, v in raw["values"].items()}
        return self.create_case(raw["display_name"], raw["description"], values, synthetic=True, as_of=as_of)

    def results(self, case_id: str) -> dict[str, ProgrammeAssessment]:
        case = self._get(case_id)
        return assess_all(self.programmes, self._profile(case), as_of=self._as_of(case),
                          qualitative=self._assessments(case))

    def state(self, case: Case) -> State:
        if case.confirmed_at:
            return "confirmed"
        if self.pending_review(case):
            return "awaiting_review"
        return "ready_to_confirm"

    def pending_review(self, case: Case) -> list[str]:
        sha = description_hash(self._profile(case).description)
        return [rid for rid, qa in self._assessments(case).items()
                if qa.review_state == "provisional" and qa.description_sha256 == sha]

    def view(self, case_id: str) -> dict[str, Any]:
        case = self._get(case_id)
        profile = self._profile(case)
        results = self.results(case_id)
        by_id = {p.id: p for p in self.programmes}
        outcomes: dict[str, int] = {}
        for a in results.values():
            outcomes[a.outcome] = outcomes.get(a.outcome, 0) + 1
        return {
            "id": case.id, "created_at": case.created_at, "updated_at": case.updated_at,
            "state": self.state(case), "as_of": self._as_of(case).isoformat(), "fixed_as_of": case.as_of,
            "profile": profile.model_dump(mode="json"),
            "pending_review": self.pending_review(case),
            "assessments": {k: v.model_dump(mode="json") for k, v in self._assessments(case).items()},
            "outcome_counts": outcomes,
            "confirmed_at": case.confirmed_at, "confirmed_snapshot_sha256": case.confirmed_snapshot_sha256,
            "catalogue_changed_since_confirmation": bool(
                case.confirmed_snapshot_json
                and json.loads(case.confirmed_snapshot_json).get("catalogue_fingerprint")
                != catalogue_fingerprint(self.programmes)),
            "results": [
                {**a.model_dump(mode="json"),
                 "programme": {"funding_type": by_id[pid].funding_type, "benefit_en": by_id[pid].benefit_en,
                               "summary_en": by_id[pid].summary_en, "availability": by_id[pid].availability,
                               "verification_state": by_id[pid].verification_state,
                               "known_limitations": by_id[pid].known_limitations,
                               "sources": [s.model_dump(mode="json") for s in by_id[pid].sources]}}
                for pid, a in results.items()],
        }

    # ------------------------------------------------------------ founder edits
    def update_profile(self, case_id: str, values: dict[str, Any] | None = None,
                       description: str | None = None, display_name: str | None = None) -> Case:
        """values: field -> new value, or None to remove (= 'unknown')."""
        case = self._get(case_id)
        profile = self._profile(case)
        changes: list[dict[str, Any]] = []
        for name, raw in (values or {}).items():
            if name not in FIELD_SPECS:
                raise InvalidInput(f"unknown profile field '{name}'")
            old = profile.get(name)
            if raw is None:
                if old is not None:
                    profile.values.pop(name)
                    changes.append({"field": name, "old": old.value, "new": None})
                continue
            try:
                new = coerce(name, raw)
            except ValueError as exc:
                raise InvalidInput(str(exc)) from exc
            if old is not None and old.value == new:
                continue
            profile = profile.with_value(name, new, provenance="founder_corrected" if old else "founder_declared")
            changes.append({"field": name, "old": old.value if old else None, "new": new})
        assessments = self._assessments(case)
        if display_name is not None and display_name.strip() != profile.display_name:
            profile.display_name = display_name.strip() or profile.display_name
            changes.append({"field": "display_name"})
        if description is not None and description.strip() != profile.description:
            old_sha = description_hash(profile.description)
            profile.description = description.strip()
            new_sha = description_hash(profile.description)
            stale = sorted(k for k, v in assessments.items() if v.description_sha256 != new_sha)
            for k in stale:
                assessments.pop(k)
            changes.append({"field": "description", "old_sha256": old_sha, "new_sha256": new_sha})
            if stale:
                self._audit(case.id, "system", "assessments_invalidated",
                            {"reason": "project description changed", "requirement_ids": stale})
        if not changes:
            return case
        self._audit(case.id, "founder", "profile_updated", {"changes": changes})
        self._save(case, profile, assessments, reason="profile changed")
        return case

    # ------------------------------------------------------------ AI assessor
    def run_ai(self, case_id: str) -> AssessorRun:
        case = self._get(case_id)
        profile = self._profile(case)
        before = self._assessments(case)
        after, run = assess_qualitative(self.programmes, profile, self.llm, as_of=self._as_of(case),
                                        existing=before)
        changed = {k: v for k, v in after.items() if before.get(k) != v}
        self._audit(case.id, "ai", "ai_assessment_run", {
            "provider": run.provider, "description_sha256": run.description_sha256,
            "calls": run.calls, "cache_hits": run.cache_hits, "total_tokens": run.total_tokens,
            "programmes": [p.model_dump(mode="json") for p in run.programmes],
            "verdicts": {k: {"status": v.status, "evidence": len(v.evidence),
                             "rejected_quotes": len(v.unverified_quotes), "model": v.model}
                         for k, v in changed.items()}})
        merged = dict(before)
        merged.update(after)
        self._save(case, assessments=merged, reason="AI assessment re-run" if changed else None)
        return run

    # ------------------------------------------------------------ human checkpoint
    def _known_llm_rule(self, rid: str) -> None:
        if not any(r.id == rid and r.evaluation == "llm_assessed" for p in self.programmes for r in p.requirements):
            raise InvalidInput(f"'{rid}' is not a qualitative criterion")

    def approve(self, case_id: str, rid: str, note: str | None = None) -> Case:
        case = self._get(case_id)
        if rid not in self.pending_review(case):
            raise InvalidAction(f"'{rid}' has no provisional assessment to approve")
        qa = checkpoint.approve(self._assessments(case), rid, note)
        self._audit(case.id, "founder", "assessment_approved",
                    {"requirement_id": rid, "status": qa[rid].status, "evidence": qa[rid].evidence, "note": note})
        self._save(case, assessments=qa, reason="assessment approved")
        return case

    def override(self, case_id: str, rid: str, status: str, note: str) -> Case:
        case = self._get(case_id)
        self._known_llm_rule(rid)
        try:
            qa = checkpoint.override(self._assessments(case), rid, status, note, self._profile(case).description)
        except ValueError as exc:
            raise InvalidInput(str(exc)) from exc
        self._audit(case.id, "founder", "assessment_overridden",
                    {"requirement_id": rid, "status": qa[rid].status, "ai_status": qa[rid].ai_status, "note": note})
        self._save(case, assessments=qa, reason="assessment overridden")
        return case

    def reset_assessment(self, case_id: str, rid: str) -> Case:
        case = self._get(case_id)
        current = self._assessments(case)
        if rid not in current:
            raise InvalidAction(f"'{rid}' has no assessment to reset")
        self._audit(case.id, "founder", "assessment_reset", {"requirement_id": rid})
        self._save(case, assessments=checkpoint.reset(current, rid), reason="assessment reset")
        return case

    # ------------------------------------------------------------ the gate
    def confirm(self, case_id: str) -> dict[str, Any]:
        case = self._get(case_id)
        if case.confirmed_at:
            raise InvalidAction("results are already confirmed")
        pending = self.pending_review(case)
        if pending:
            raise GateClosed(f"{len(pending)} AI assessment(s) still need your review: {', '.join(pending)}")
        results = self.results(case_id)
        snapshot = {
            "case_id": case.id, "as_of": self._as_of(case).isoformat(),
            "catalogue_fingerprint": catalogue_fingerprint(self.programmes),
            "profile": self._profile(case).model_dump(mode="json"),
            "assessments": {k: v.model_dump(mode="json") for k, v in self._assessments(case).items()},
            "results": {k: v.model_dump(mode="json") for k, v in results.items()},
        }
        sha = _sha(snapshot)
        case.confirmed_at = _now()
        case.confirmed_snapshot_json = _canon(snapshot)
        case.confirmed_snapshot_sha256 = sha
        self._audit(case.id, "founder", "results_confirmed",
                    {"snapshot_sha256": sha, "outcomes": {k: v.outcome for k, v in results.items()}})
        self._save(case)
        return {"confirmed_at": case.confirmed_at, "snapshot_sha256": sha}

    def confirmed_snapshot(self, case_id: str) -> dict[str, Any]:
        """For later phases (drafts, exports): refuses unless the founder confirmed."""
        case = self._get(case_id)
        if not case.confirmed_at or not case.confirmed_snapshot_json:
            raise GateClosed("the founder has not confirmed the results yet")
        snap = json.loads(case.confirmed_snapshot_json)
        if _sha(snap) != case.confirmed_snapshot_sha256:
            raise CaseError("confirmed snapshot failed its integrity check")
        return snap

    # ------------------------------------------------------------ deliverables (gate: confirmed only)
    def _draft_view(self, d: Draft, current_sha: str | None) -> dict[str, Any]:
        return {"id": d.id, "kind": d.kind, "status": d.status, "title": d.title,
                "paragraphs": json.loads(d.paragraphs_json), "ai_paragraphs": json.loads(d.ai_paragraphs_json),
                "fact_keys": json.loads(d.fact_keys_json), "missing_information": json.loads(d.missing_information_json),
                "checks": json.loads(d.checks_json), "edited": d.edited, "model": d.model, "provider": d.provider,
                "prompt_tokens": d.prompt_tokens, "completion_tokens": d.completion_tokens, "cached": d.cached,
                "created_at": d.created_at, "approved_at": d.approved_at, "snapshot_sha256": d.snapshot_sha256,
                "stale": d.snapshot_sha256 != current_sha}

    def _drafts(self, case: Case) -> list[dict[str, Any]]:
        rows = self.session.exec(select(Draft).where(Draft.case_id == case.id)
                                 .order_by(Draft.created_at.desc())).all()  # type: ignore[attr-defined]
        return [self._draft_view(d, case.confirmed_snapshot_sha256) for d in rows]

    def _brief(self, case_id: str):
        from ..deliverables.brief import build_brief
        snap = self.confirmed_snapshot(case_id)
        case = self._get(case_id)
        return case, snap, build_brief(snap, case.confirmed_snapshot_sha256 or "", self.programmes)

    def deliverables(self, case_id: str) -> dict[str, Any]:
        case, _, brief = self._brief(case_id)
        return {"brief": brief.model_dump(mode="json"), "drafts": self._drafts(case),
                "llm": self.llm.provider.status()}

    def generate_draft(self, case_id: str) -> dict[str, Any]:
        from ..deliverables.drafter import generate_draft
        from ..llm.base import LLMError
        snap = self.confirmed_snapshot(case_id)
        case = self._get(case_id)
        try:
            r = generate_draft(snap, self.llm)
        except LLMError as exc:
            self._audit(case.id, "ai", "draft_failed", {"error": exc.to_dict()})
            self.session.commit()
            raise LLMStepFailed(f"The AI draft could not be generated ({exc.code}): {exc.message}") from exc
        d = Draft(id=str(uuid.uuid4()), case_id=case.id, kind=r.kind, snapshot_sha256=case.confirmed_snapshot_sha256 or "",
                  title=r.title, paragraphs_json=_canon(r.paragraphs), ai_paragraphs_json=_canon(r.paragraphs),
                  fact_keys_json=_canon(r.fact_keys), missing_information_json=_canon(r.missing_information),
                  checks_json=_canon([c.model_dump() for c in r.checks]), model=r.model, provider=r.provider,
                  prompt_tokens=r.prompt_tokens, completion_tokens=r.completion_tokens, cached=r.cached, created_at=_now())
        self.session.add(d)
        self._audit(case.id, "ai", "draft_generated", {
            "draft_id": d.id, "kind": d.kind, "model": r.model, "provider": r.provider,
            "calls": 0 if r.cached else 1, "cache_hits": 1 if r.cached else 0,
            "total_tokens": 0 if r.cached else r.prompt_tokens + r.completion_tokens,
            "checks": len(r.checks), "text_sha256": _sha(r.paragraphs)})
        self.session.commit()
        return self._draft_view(d, case.confirmed_snapshot_sha256)

    def _get_draft(self, case_id: str, draft_id: str) -> tuple[Case, Draft]:
        case = self._get(case_id)
        d = self.session.get(Draft, draft_id)
        if d is None or d.case_id != case_id:
            raise CaseNotFound(f"draft '{draft_id}' not found")
        return case, d

    def edit_draft(self, case_id: str, draft_id: str, title: str, paragraphs: list[str]) -> dict[str, Any]:
        from ..deliverables.drafter import check_draft
        snap = self.confirmed_snapshot(case_id)
        case, d = self._get_draft(case_id, draft_id)
        if d.snapshot_sha256 != case.confirmed_snapshot_sha256:
            raise InvalidAction("this draft belongs to an earlier confirmation; generate a new one")
        paragraphs = [x.strip() for x in paragraphs if x.strip()]
        if not paragraphs or not title.strip():
            raise InvalidInput("a draft needs a title and at least one paragraph")
        keys = json.loads(d.fact_keys_json)
        d.title, d.paragraphs_json, d.edited, d.status, d.approved_at = title.strip(), _canon(paragraphs), True, "provisional", None
        d.checks_json = _canon([c.model_dump() for c in check_draft(paragraphs, keys, snap)])
        self.session.add(d)
        self._audit(case.id, "founder", "draft_edited", {"draft_id": d.id, "text_sha256": _sha(paragraphs)})
        self.session.commit()
        return self._draft_view(d, case.confirmed_snapshot_sha256)

    def approve_draft(self, case_id: str, draft_id: str) -> dict[str, Any]:
        self.confirmed_snapshot(case_id)
        case, d = self._get_draft(case_id, draft_id)
        if d.snapshot_sha256 != case.confirmed_snapshot_sha256:
            raise InvalidAction("this draft belongs to an earlier confirmation; generate a new one")
        if d.status == "approved":
            raise InvalidAction("draft already approved")
        d.status, d.approved_at = "approved", _now()
        self.session.add(d)
        self._audit(case.id, "founder", "draft_approved", {
            "draft_id": d.id, "edited": d.edited, "open_checks": len(json.loads(d.checks_json)),
            "text_sha256": _sha(json.loads(d.paragraphs_json))})
        self.session.commit()
        return self._draft_view(d, case.confirmed_snapshot_sha256)

    def delete_draft(self, case_id: str, draft_id: str) -> None:
        case, d = self._get_draft(case_id, draft_id)
        self.session.delete(d)
        self._audit(case.id, "founder", "draft_deleted", {"draft_id": draft_id})
        self.session.commit()

    def export(self, case_id: str, fmt: str, include_personal: bool = False) -> tuple[str, str, str]:
        """Returns (content, media_type, filename). Gate: confirmed results only."""
        from ..deliverables.dates import to_ics
        from ..deliverables.dossier import dossier_data, to_html, to_markdown
        case, snap, brief = self._brief(case_id)
        slug = "".join(ch if ch.isalnum() else "-" for ch in brief.company.lower()).strip("-")[:40] or "case"
        if fmt == "ics":
            content, media, name = to_ics(brief.key_dates, brief.company), "text/calendar", f"grantpilot-{slug}.ics"
        elif fmt in ("md", "html"):
            data = dossier_data({"confirmed_at": case.confirmed_at}, snap, brief, self._drafts(case),
                                self.programmes, self.audit(case_id), include_personal=include_personal)
            if fmt == "md":
                content, media, name = to_markdown(data), "text/markdown", f"grantpilot-{slug}.md"
            else:
                content, media, name = to_html(data), "text/html", f"grantpilot-{slug}.html"
        else:
            raise InvalidInput("format must be md, html or ics")
        self._audit(case.id, "founder", "export_generated", {"format": fmt, "include_personal": include_personal, "content_sha256":
                    hashlib.sha256(content.encode("utf-8")).hexdigest(), "snapshot_sha256": case.confirmed_snapshot_sha256})
        self.session.commit()
        return content, media, name

    # ------------------------------------------------------------ audit / delete
    def audit(self, case_id: str) -> dict[str, Any]:
        self._get(case_id)
        events = self.session.exec(select(AuditEvent).where(AuditEvent.case_id == case_id)
                                   .order_by(AuditEvent.seq)).all()  # type: ignore[arg-type]
        prev, valid, broken_at = GENESIS, True, None
        out = []
        for i, e in enumerate(events, start=1):
            detail = json.loads(e.detail_json)
            body = {"case_id": e.case_id, "seq": e.seq, "ts": e.ts, "actor": e.actor, "action": e.action,
                    "detail": detail, "prev_hash": e.prev_hash}
            if valid and (e.seq != i or e.prev_hash != prev or _sha(body) != e.hash):
                valid, broken_at = False, e.seq
            prev = e.hash
            out.append({"seq": e.seq, "ts": e.ts, "actor": e.actor, "action": e.action, "detail": detail,
                        "hash": e.hash})
        return {"chain_valid": valid, "broken_at_seq": broken_at, "events": out}

    def delete(self, case_id: str) -> None:
        """Founder's right to erasure: removes the case and its audit trail."""
        case = self._get(case_id)
        for e in self.session.exec(select(AuditEvent).where(AuditEvent.case_id == case_id)).all():
            self.session.delete(e)
        for d in self.session.exec(select(Draft).where(Draft.case_id == case_id)).all():
            self.session.delete(d)
        self.session.delete(case)
        self.session.commit()
