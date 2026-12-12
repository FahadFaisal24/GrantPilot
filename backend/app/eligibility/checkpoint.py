"""Human approval checkpoint for qualitative assessments (no LLM).

AI assessments are created with review_state="provisional". Only these
functions turn them into decisions:
  approve()   the founder accepts the AI verdict and its evidence
  override()  the founder replaces the verdict with their own (a note is required)
  reset()     drop a decision so the criterion is assessed again

All functions return a new dict; the input is never modified.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .engine import QualitativeAssessment, description_hash

Assessments = dict[str, QualitativeAssessment]
_OVERRIDE_STATUSES = ("MET", "NOT_MET", "MISSING_INFO", "NEEDS_EXPERT")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def approve(assessments: Assessments, requirement_id: str, note: str | None = None) -> Assessments:
    qa = assessments.get(requirement_id)
    if qa is None:
        raise KeyError(f"no assessment for '{requirement_id}'")
    if qa.review_state != "provisional":
        raise ValueError(f"'{requirement_id}' is already {qa.review_state}")
    out = dict(assessments)
    out[requirement_id] = qa.model_copy(update=dict(
        review_state="approved", reviewer_note=note, reviewed_at=_now()))
    return out


def override(assessments: Assessments, requirement_id: str, status: str, note: str,
             description: str) -> Assessments:
    """The founder's own decision. Requires a note: the reason is part of the audit trail."""
    status = status.strip().upper()
    if status not in _OVERRIDE_STATUSES:
        raise ValueError(f"status must be one of {_OVERRIDE_STATUSES}")
    if not note or not note.strip():
        raise ValueError("an override needs a short reason")
    prev = assessments.get(requirement_id)
    out = dict(assessments)
    out[requirement_id] = QualitativeAssessment(
        requirement_id=requirement_id, status=status,  # type: ignore[arg-type]
        explanation=f"Founder decision: {note.strip()}",
        evidence=[], assessed_by="founder", review_state="overridden",
        ai_status=prev.status if prev and prev.assessed_by == "llm" else None,
        model=prev.model if prev else None,
        description_sha256=description_hash(description),
        reviewer_note=note.strip(), reviewed_at=_now(),
        created_at=prev.created_at if prev else _now(),
    )
    return out


def reset(assessments: Assessments, requirement_id: str) -> Assessments:
    out = dict(assessments)
    out.pop(requirement_id, None)
    return out


def pending_review(assessments: Assessments) -> list[str]:
    return [rid for rid, qa in assessments.items() if qa.review_state == "provisional"]
