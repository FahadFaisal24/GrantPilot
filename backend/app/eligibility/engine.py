"""Deterministic eligibility engine (no LLM, no network).

Requirement status:
  MET                 conditions satisfied by profile values
  NOT_MET             at least one condition contradicted by a profile value
  MISSING_INFO        a needed profile value is absent (never treated as MET)
  NEEDS_EXPERT        legal/tax/procedural judgment for a human professional
  ASSESSMENT_PENDING  qualitative rule awaiting an evidence-backed LLM
                      assessment (supplied later via `qualitative`)

Programme outcome (deliberately never "ELIGIBLE"):
  SOURCE_UNVERIFIED   no accessible official source -> nothing asserted
  NOT_ELIGIBLE        a mandatory rule / whole OR-group is NOT_MET
  INFO_MISSING        no blocker, but information is missing
  NEEDS_ASSESSMENT    no blocker/missing info, qualitative rules pending
  PRELIMINARY_MATCH   all assessable rules met; expert checks may remain
  AWAITING_REVIEW     the outcome depends on provisional AI assessments that a
                      human has not yet approved (`provisional_outcome` says
                      what it would be once approved)

Qualitative assessments are provisional until approved or overridden by a
human (see eligibility/checkpoint.py). An assessment made on a different
project description than the current one is stale and ignored.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from collections import OrderedDict
from typing import Literal

from pydantic import BaseModel

from ..catalogue.schemas import FIELD_SPECS, Condition, Programme, Requirement
from .profile import FounderProfile, with_derived

ReqStatus = Literal["MET", "NOT_MET", "MISSING_INFO", "NEEDS_EXPERT", "ASSESSMENT_PENDING"]
Outcome = Literal["SOURCE_UNVERIFIED", "NOT_ELIGIBLE", "INFO_MISSING", "NEEDS_ASSESSMENT",
                  "PRELIMINARY_MATCH", "AWAITING_REVIEW"]
ReviewState = Literal["provisional", "approved", "overridden"]


def description_hash(text: str) -> str:
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()

_OP_TEXT = {"lt": "<", "lte": "≤", "gt": ">", "gte": "≥", "eq": "=", "neq": "≠",
            "in": "in", "not_in": "not in", "is_true": "is true", "is_false": "is false"}


class ConditionResult(BaseModel):
    field: str
    operator: str
    expected: str
    actual: str | None
    actual_provenance: str | None
    status: Literal["MET", "NOT_MET", "MISSING_INFO"]


class QualitativeAssessment(BaseModel):
    """Produced by the AI assessor (always provisional) or by a human."""
    requirement_id: str | None = None
    status: Literal["MET", "NOT_MET", "MISSING_INFO", "NEEDS_EXPERT"]
    explanation: str
    evidence: list[str] = []            # verbatim quotes verified in the project description
    unverified_quotes: list[str] = []   # quotes the model gave that were NOT found (discarded)
    assessed_by: Literal["llm", "founder"] = "llm"
    model: str | None = None
    provider: str | None = None
    description_sha256: str | None = None
    review_state: ReviewState = "provisional"
    ai_status: str | None = None        # what the AI said, kept when a human overrides
    reviewer_note: str | None = None
    reviewed_at: str | None = None
    created_at: str | None = None


class RequirementResult(BaseModel):
    requirement_id: str
    description_en: str
    category: str
    evaluation: str
    status: ReqStatus
    explanation: str
    conditions: list[ConditionResult] = []
    group_id: str | None = None
    group_label: str | None = None
    quote_fr: str
    source_id: str
    review_status: str
    qualitative: QualitativeAssessment | None = None
    provisional: bool = False  # status comes from an AI assessment not yet approved by a human


class GroupResult(BaseModel):
    group_id: str
    label: str
    status: ReqStatus
    member_ids: list[str]
    satisfied_by: list[str] = []


class ActionItem(BaseModel):
    kind: Literal["provide_info", "blocker", "expert_check", "qualitative_check", "next_step",
                  "review_assessment"]
    requirement_id: str
    text: str
    field: str | None = None


class ProgrammeAssessment(BaseModel):
    programme_id: str
    programme_name: str
    outcome: Outcome
    provisional_outcome: Outcome | None = None  # set when outcome == AWAITING_REVIEW
    summary: str
    requirements: list[RequirementResult]
    groups: list[GroupResult]
    actions: list[ActionItem]
    counts: dict[str, int]
    catalogue_review_status: str
    human_validated_rules: int
    total_rules: int


# ---------------------------------------------------------------- conditions

def _fmt(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:,.0f}" if v >= 1000 else (f"{v:g}")
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v)


def _expected(c: Condition) -> str:
    if c.operator in ("is_true", "is_false"):
        return _OP_TEXT[c.operator]
    v = c.value_number if c.value_number is not None else (c.value_date or c.value_text)
    return f"{_OP_TEXT[c.operator]} {_fmt(v)}"


def evaluate_condition(c: Condition, profile: FounderProfile) -> ConditionResult:
    pv = profile.get(c.field)
    base = dict(field=c.field, operator=c.operator, expected=_expected(c))
    if pv is None:
        return ConditionResult(**base, actual=None, actual_provenance=None, status="MISSING_INFO")
    actual = pv.value
    ftype = FIELD_SPECS[c.field][0]
    if ftype == "bool":
        ok = actual is True if c.operator == "is_true" else actual is False
    elif ftype in ("number", "date"):
        target = c.value_number if ftype == "number" else dt.date.fromisoformat(c.value_date)
        ok = {"lt": actual < target, "lte": actual <= target, "gt": actual > target,
              "gte": actual >= target, "eq": actual == target, "neq": actual != target}[c.operator]
    else:
        a = str(actual).strip().casefold()
        options = [o.strip().casefold() for o in (c.value_text or "").split(",")]
        ok = {"eq": a == options[0], "neq": a != options[0],
              "in": a in options, "not_in": a not in options}[c.operator]
    return ConditionResult(**base, actual=_fmt(actual), actual_provenance=pv.provenance,
                           status="MET" if ok else "NOT_MET")


# ---------------------------------------------------------------- requirements

def evaluate_requirement(
    r: Requirement, profile: FounderProfile,
    programme_outcomes: dict[str, "ProgrammeAssessment"],
    qualitative: dict[str, QualitativeAssessment],
) -> RequirementResult:
    common = dict(requirement_id=r.id, description_en=r.description_en, category=r.category, evaluation=r.evaluation,
                  group_id=r.group_id if r.group_logic == "any" else None,
                  group_label=r.group_label if r.group_logic == "any" else None,
                  quote_fr=r.quote_fr, source_id=r.source_id, review_status=r.review_status)

    if r.evaluation == "expert_review":
        return RequirementResult(**common, status="NEEDS_EXPERT",
                                 explanation="Requires confirmation by a qualified person (not decided by GrantPilot).")

    if r.evaluation == "llm_assessed":
        qa = qualitative.get(r.id)
        if qa is not None and qa.description_sha256 and qa.description_sha256 != description_hash(profile.description):
            return RequirementResult(**common, status="ASSESSMENT_PENDING", qualitative=qa,
                                     explanation="The project description changed since this criterion was assessed: reassessment needed.")
        if qa is None:
            return RequirementResult(**common, status="ASSESSMENT_PENDING",
                                     explanation="Qualitative criterion: to be assessed from the project description with cited evidence.")
        return RequirementResult(**common, status=qa.status, explanation=qa.explanation, qualitative=qa,
                                 provisional=qa.review_state == "provisional")

    if r.depends_on_programme:
        dep = programme_outcomes.get(r.depends_on_programme)
        if dep is None:
            return RequirementResult(**common, status="MISSING_INFO",
                                     explanation=f"Depends on '{r.depends_on_programme}', which was not assessed.")
        mapping = {"PRELIMINARY_MATCH": "MET", "NOT_ELIGIBLE": "NOT_MET", "INFO_MISSING": "MISSING_INFO",
                   "NEEDS_ASSESSMENT": "MISSING_INFO", "AWAITING_REVIEW": "MISSING_INFO",
                   "SOURCE_UNVERIFIED": "NEEDS_EXPERT"}
        status = mapping[dep.outcome]
        words = {"PRELIMINARY_MATCH": "a preliminary match", "NOT_ELIGIBLE": "not eligible on the facts given",
                 "INFO_MISSING": "missing information", "NEEDS_ASSESSMENT": "still being assessed",
                 "AWAITING_REVIEW": "awaiting your review", "SOURCE_UNVERIFIED": "not verifiable"}[dep.outcome]
        return RequirementResult(**common, status=status,
                                 explanation=f"Requires {dep.programme_name}, which is currently {words}.")

    results = [evaluate_condition(c, profile) for c in r.conditions]
    if any(c.status == "NOT_MET" for c in results):
        status = "NOT_MET"
    elif any(c.status == "MISSING_INFO" for c in results):
        status = "MISSING_INFO"
    else:
        status = "MET"
    parts = []
    for c in results:
        mark = {"MET": "✓", "NOT_MET": "✗", "MISSING_INFO": "?"}[c.status]
        actual = c.actual if c.actual is not None else "unknown"
        parts.append(f"{c.field} = {actual} (required {c.expected}) {mark}")
    return RequirementResult(**common, status=status, explanation="; ".join(parts), conditions=results)


def _combine_any(statuses: list[str]) -> ReqStatus:
    if "MET" in statuses:
        return "MET"
    if all(s == "NOT_MET" for s in statuses):
        return "NOT_MET"
    if "MISSING_INFO" in statuses:
        return "MISSING_INFO"
    if "ASSESSMENT_PENDING" in statuses:
        return "ASSESSMENT_PENDING"
    if "NEEDS_EXPERT" in statuses:
        # Only an expert-checked alternative is left open: the group is not
        # satisfied yet, so it must not yield a preliminary match.
        return "MISSING_INFO"
    return "NOT_MET"


# ---------------------------------------------------------------- programme

def assess_programme(
    prog: Programme, profile: FounderProfile,
    programme_outcomes: dict[str, ProgrammeAssessment] | None = None,
    qualitative: dict[str, QualitativeAssessment] | None = None,
) -> ProgrammeAssessment:
    programme_outcomes = programme_outcomes or {}
    qualitative = qualitative or {}
    active = [r for r in prog.requirements if r.review_status != "rejected"]
    results = [evaluate_requirement(r, profile, programme_outcomes, qualitative) for r in active]
    by_id = {r.requirement_id: r for r in results}

    group_results, statuses = _units(results, active, provisional_as_pending=False)
    outcome = _outcome(prog, statuses)
    provisional_outcome: Outcome | None = None
    if any(r.provisional for r in results):
        # What would we conclude from human-approved and deterministic facts alone?
        _, firm = _units(results, active, provisional_as_pending=True)
        if _outcome(prog, firm) != outcome:
            provisional_outcome, outcome = outcome, "AWAITING_REVIEW"

    actions = build_actions(results, group_results, by_id)
    counts = {s: sum(r.status == s for r in results)
              for s in ("MET", "NOT_MET", "MISSING_INFO", "NEEDS_EXPERT", "ASSESSMENT_PENDING")}
    n_det = sum(r.evaluation == "deterministic" for r in results)
    summary = _summary(prog, outcome, counts, group_results, n_det, provisional_outcome)
    return ProgrammeAssessment(
        programme_id=prog.id, programme_name=prog.name, outcome=outcome,
        provisional_outcome=provisional_outcome, summary=summary,
        requirements=results, groups=group_results, actions=actions, counts=counts,
        catalogue_review_status=prog.review_status,
        human_validated_rules=sum(r.review_status == "validated" for r in active),
        total_rules=len(active),
    )


def _units(results: list[RequirementResult], active: list[Requirement],
           provisional_as_pending: bool) -> tuple[list[GroupResult], list[str]]:
    """Collapse requirements into mandatory units (single rules and OR-groups)."""
    def st(r: RequirementResult) -> str:
        return "ASSESSMENT_PENDING" if provisional_as_pending and r.provisional else r.status

    groups: "OrderedDict[str, list[RequirementResult]]" = OrderedDict()
    statuses: list[str] = []
    for r, req in zip(results, active):
        if req.group_logic == "any" and req.group_id:
            groups.setdefault(req.group_id, []).append(r)
        else:
            statuses.append(st(r))
    group_results = []
    for gid, members in groups.items():
        g_status = _combine_any([st(m) for m in members])
        group_results.append(GroupResult(
            group_id=gid, label=members[0].group_label or gid, status=g_status,
            member_ids=[m.requirement_id for m in members],
            satisfied_by=[m.requirement_id for m in members if st(m) == "MET"]))
        statuses.append(g_status)
    return group_results, statuses


def _outcome(prog: Programme, statuses: list[str]) -> Outcome:
    if prog.verification_state == "source_unverified":
        return "SOURCE_UNVERIFIED"
    if "NOT_MET" in statuses:
        return "NOT_ELIGIBLE"
    if "MISSING_INFO" in statuses:
        return "INFO_MISSING"
    if "ASSESSMENT_PENDING" in statuses:
        return "NEEDS_ASSESSMENT"
    return "PRELIMINARY_MATCH"


def _summary(prog: Programme, outcome: Outcome, counts: dict[str, int], groups: list[GroupResult],
             n_deterministic: int, provisional_outcome: Outcome | None = None) -> str:
    if outcome == "SOURCE_UNVERIFIED":
        return "Official source could not be accessed: GrantPilot makes no eligibility statement."
    if outcome == "AWAITING_REVIEW":
        text = (f"Depends on AI assessments awaiting your review; if you approve them the result would be "
                f"{provisional_outcome}.")
        if counts["NEEDS_EXPERT"]:
            text += f" {counts['NEEDS_EXPERT']} point(s) need confirmation by a professional."
        return text
    text = {
        "NOT_ELIGIBLE": "At least one mandatory condition is not met based on the information provided.",
        "INFO_MISSING": "No blocking condition found, but some information is missing.",
        "NEEDS_ASSESSMENT": "Factual conditions are met; qualitative criteria still need an evidence-based assessment.",
        "PRELIMINARY_MATCH": "All assessable conditions are met (preliminary, not a guarantee of eligibility or funding).",
    }[outcome]
    if n_deterministic == 0 and outcome == "NEEDS_ASSESSMENT":
        text = "No factual condition could be checked automatically from the accessible source; only qualitative criteria remain."
    if counts["NEEDS_EXPERT"]:
        text += f" {counts['NEEDS_EXPERT']} point(s) need confirmation by a professional."
    return text


def build_actions(results: list[RequirementResult], groups: list[GroupResult],
                  by_id: dict[str, RequirementResult]) -> list[ActionItem]:
    actions: list[ActionItem] = []
    failed_groups = {g.group_id for g in groups if g.status != "MET"}
    seen_fields: set[str] = set()
    for r in results:
        in_any_group = r.group_id is not None
        if in_any_group and r.group_id not in failed_groups:
            continue  # alternative already satisfied: nothing to do
        if r.status == "MISSING_INFO":
            context = ""
            if in_any_group:  # explain why this alternative matters: the others failed
                failed = [m for m in results if m.group_id == r.group_id and m.status == "NOT_MET"]
                if failed:
                    context = " — other option not met: " + "; ".join(
                        c_.field + " is " + str(c_.actual) + ", required " + c_.expected
                        for m in failed for c_ in m.conditions if c_.status == "NOT_MET")
            for c in r.conditions:
                if c.status == "MISSING_INFO" and c.field not in seen_fields:
                    seen_fields.add(c.field)
                    actions.append(ActionItem(kind="provide_info", requirement_id=r.requirement_id, field=c.field,
                                              text=f"Provide: {FIELD_SPECS[c.field][3]} (needed for: {r.description_en}){context}"))
            if r.evaluation == "llm_assessed":
                actions.append(ActionItem(
                    kind="provide_info", requirement_id=r.requirement_id,
                    text=f"No evidence found in your project description for: {r.description_en} — "
                         f"add details, or confirm it yourself at the review step."))
            elif not r.conditions:
                actions.append(ActionItem(kind="provide_info", requirement_id=r.requirement_id, text=r.explanation))
        elif r.provisional and r.status in ("MET", "NOT_MET"):
            verdict = "supported" if r.status == "MET" else "contradicted"
            actions.append(ActionItem(kind="review_assessment", requirement_id=r.requirement_id,
                                      text=f"Review AI assessment ({verdict} by your description): {r.description_en}"))
        elif r.status == "NOT_MET" and not in_any_group:
            gap = "; ".join(f"{c.field} is {c.actual}, required {c.expected}"
                            for c in r.conditions if c.status == "NOT_MET") or r.explanation
            actions.append(ActionItem(kind="blocker", requirement_id=r.requirement_id,
                                      text=f"Blocking: {r.description_en} — {gap}."))
        elif r.status == "NEEDS_EXPERT" and r.category == "procedure":
            actions.append(ActionItem(kind="next_step", requirement_id=r.requirement_id,
                                      text=f"Next step: {r.description_en}"))
        elif r.status == "NEEDS_EXPERT":
            who = ("Check in the official rules or with the programme team" if r.category == "applicant"
                   else "Confirm with an accountant/adviser")
            actions.append(ActionItem(kind="expert_check", requirement_id=r.requirement_id,
                                      text=f"{who}: {r.description_en}"))
        elif r.status == "ASSESSMENT_PENDING":
            actions.append(ActionItem(kind="qualitative_check", requirement_id=r.requirement_id,
                                      text=f"To assess from your project description: {r.description_en}"))
    for g in groups:
        if g.status == "NOT_MET":
            actions.append(ActionItem(kind="blocker", requirement_id=f"group:{g.group_id}",
                                      text=f"Blocking: none of the alternatives is met — {g.label}."))
    order = {"blocker": 0, "review_assessment": 1, "provide_info": 2, "qualitative_check": 3,
             "expert_check": 4, "next_step": 5}
    return sorted(actions, key=lambda a: order[a.kind])


# ---------------------------------------------------------------- catalogue

def assess_all(
    programmes: list[Programme], profile: FounderProfile, as_of: dt.date | None = None,
    qualitative: dict[str, QualitativeAssessment] | None = None,
) -> dict[str, ProgrammeAssessment]:
    """Assess every programme, resolving inter-programme dependencies first."""
    as_of = as_of or dt.date.today()
    prof = with_derived(profile, as_of)
    by_id = {p.id: p for p in programmes}
    done: dict[str, ProgrammeAssessment] = {}
    visiting: set[str] = set()

    def run(pid: str) -> None:
        if pid in done:
            return
        if pid in visiting:
            raise ValueError(f"dependency cycle involving '{pid}'")
        visiting.add(pid)
        for r in by_id[pid].requirements:
            if r.depends_on_programme and r.depends_on_programme in by_id:
                run(r.depends_on_programme)
        done[pid] = assess_programme(by_id[pid], prof, done, qualitative)
        visiting.discard(pid)

    for pid in by_id:
        run(pid)
    return {pid: done[pid] for pid in by_id}
