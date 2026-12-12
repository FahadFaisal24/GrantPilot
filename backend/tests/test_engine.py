"""Deterministic eligibility engine tests (no LLM, no network)."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from app.catalogue.schemas import Condition, Programme, Requirement
from app.catalogue.store import load_programmes
from app.eligibility.engine import QualitativeAssessment, assess_all, assess_programme, evaluate_condition
from app.eligibility.profile import FounderProfile, ProfileValue, with_derived

AS_OF = dt.date(2026, 12, 9)
DEMO = Path(__file__).resolve().parents[1] / "demo" / "lumora_profile.json"


def profile(**values) -> FounderProfile:
    return FounderProfile(profile_id="t", display_name="t",
                          values={k: ProfileValue(value=v) for k, v in values.items()})


def req(key, conds=None, evaluation="deterministic", group=None, depends=None, category="size"):
    return Requirement(id=f"p.{key}", programme_id="p", description_en=key, category=category,
                       evaluation=evaluation, conditions=conds or [], group_id=group,
                       group_logic="any" if group else "all", group_label=group, depends_on_programme=depends,
                       quote_fr="q", source_id="s", source_text_sha256="x", quote_verified=True,
                       review_status="curated")


def prog(*reqs, pid="p", state="source_verified") -> Programme:
    return Programme(id=pid, name=pid, funding_type="grant", summary_en=None, availability="rolling",
                     verification_state=state, sources=[], requirements=list(reqs))


C = Condition


# ------------------------------------------------------------- conditions

@pytest.mark.parametrize("op,val,actual,expected", [
    ("lt", 250, 4, "MET"), ("lt", 250, 250, "NOT_MET"), ("lte", 250, 250, "MET"),
    ("gte", 0.2, 0.19, "NOT_MET"), ("gte", 0.2, 0.2, "MET"),
])
def test_numeric_operators(op, val, actual, expected):
    field = "rd_expense_ratio" if val < 1 else "employees"
    r = evaluate_condition(C(field=field, operator=op, value_number=val), profile(**{field: actual}))
    assert r.status == expected


def test_missing_value_is_never_met():
    r = evaluate_condition(C(field="employees", operator="lt", value_number=250), profile())
    assert r.status == "MISSING_INFO" and r.actual is None


def test_bool_date_and_text():
    p = profile(founder_receives_are=False, company_registration_date="2025-03-14", legal_form="SAS")
    assert evaluate_condition(C(field="founder_receives_are", operator="is_false"), p).status == "MET"
    assert evaluate_condition(C(field="company_registration_date", operator="gte", value_date="2023-01-01"), p).status == "MET"
    assert evaluate_condition(C(field="legal_form", operator="in", value_text="SARL, sas"), p).status == "MET"


def test_profile_typing_rejects_bad_values():
    with pytest.raises(ValueError):
        profile(rd_expense_ratio=20)          # must be a fraction
    with pytest.raises(ValueError):
        profile(employees=True)
    with pytest.raises(ValueError):
        profile(not_a_field=1)


def test_derived_age_and_days():
    p = with_derived(profile(company_registration_date="2025-03-14"), AS_OF)
    assert p.get("days_since_activity_start").value == 635
    assert p.get("company_age_years").provenance == "derived"


# ------------------------------------------------------------- logic

def test_and_conditions_and_or_groups():
    age_18_25 = req("age", [C(field="founder_age", operator="gte", value_number=18),
                            C(field="founder_age", operator="lte", value_number=25)], group="sit")
    are = req("are", [C(field="founder_receives_are", operator="is_true")], group="sit")
    p = prog(age_18_25, are)
    a = assess_programme(p, profile(founder_age=27, founder_receives_are=True))
    assert a.groups[0].status == "MET" and a.groups[0].satisfied_by == ["p.are"]
    assert a.outcome == "PRELIMINARY_MATCH"
    b = assess_programme(p, profile(founder_age=27, founder_receives_are=False))
    assert b.groups[0].status == "NOT_MET" and b.outcome == "NOT_ELIGIBLE"
    c = assess_programme(p, profile(founder_age=27))  # ARE unknown -> missing, not failed
    assert c.outcome == "INFO_MISSING"


def test_blocker_dominates_missing_and_pending():
    p = prog(req("trl", [C(field="project_trl", operator="gte", value_number=6)]),
             req("emp", [C(field="employees", operator="lt", value_number=250)]),
             req("q", evaluation="llm_assessed"))
    a = assess_programme(p, profile(project_trl=4))
    assert a.outcome == "NOT_ELIGIBLE"
    assert a.actions[0].kind == "blocker" and "project_trl is 4" in a.actions[0].text


def test_qualitative_pending_then_supplied():
    p = prog(req("q", evaluation="llm_assessed"))
    assert assess_programme(p, profile()).outcome == "NEEDS_ASSESSMENT"
    qa = {"p.q": QualitativeAssessment(status="MET", explanation="cites evidence", evidence=["x"])}
    a = assess_programme(p, profile(), qualitative=qa)          # provisional by default
    assert a.outcome == "AWAITING_REVIEW" and a.provisional_outcome == "PRELIMINARY_MATCH"
    qa["p.q"].review_state = "approved"
    assert assess_programme(p, profile(), qualitative=qa).outcome == "PRELIMINARY_MATCH"


def test_expert_review_does_not_block_but_is_listed():
    p = prog(req("e", evaluation="expert_review", category="procedure"),
             req("emp", [C(field="employees", operator="lt", value_number=250)]))
    a = assess_programme(p, profile(employees=4))
    assert a.outcome == "PRELIMINARY_MATCH" and a.actions[0].kind == "next_step"


def test_or_group_left_only_with_expert_option_is_not_a_match():
    known = req("qpv", [C(field="business_in_qpv", operator="is_true")], group="div")
    other = req("other", evaluation="expert_review", group="div")
    a = assess_programme(prog(known, other), profile(business_in_qpv=False))
    assert a.groups[0].status == "MISSING_INFO" and a.outcome == "INFO_MISSING"
    assert any(x.kind == "expert_check" for x in a.actions)
    assert assess_programme(prog(known, other), profile(business_in_qpv=True)).outcome == "PRELIMINARY_MATCH"


def test_unverified_source_asserts_nothing():
    a = assess_programme(prog(state="source_unverified"), profile(employees=4))
    assert a.outcome == "SOURCE_UNVERIFIED"


def test_rejected_rules_are_ignored():
    r = req("trl", [C(field="project_trl", operator="gte", value_number=6)])
    r.review_status = "rejected"
    assert assess_programme(prog(r), profile(project_trl=4)).outcome == "PRELIMINARY_MATCH"


def test_programme_dependency_and_cycle_detection():
    base = prog(req("are", [C(field="founder_receives_are", operator="is_true")]), pid="acre")
    dep = prog(req("needs_acre", depends="acre"), pid="arce")
    out = assess_all([dep, base], profile(founder_receives_are=True), as_of=AS_OF)
    assert out["arce"].outcome == "PRELIMINARY_MATCH"
    out = assess_all([dep, base], profile(founder_receives_are=False), as_of=AS_OF)
    assert out["arce"].outcome == "NOT_ELIGIBLE"
    a = prog(req("x", depends="b"), pid="a")
    b = prog(req("y", depends="a"), pid="b")
    with pytest.raises(ValueError):
        assess_all([a, b], profile(), as_of=AS_OF)


# ------------------------------------------------------------- real catalogue + demo

def demo_profile() -> FounderProfile:
    raw = json.loads(DEMO.read_text(encoding="utf-8"))
    raw.pop("_note", None)
    return FounderProfile.model_validate(raw)


def test_demo_outcomes_on_real_catalogue():
    out = assess_all(load_programmes(), demo_profile(), as_of=AS_OF)
    assert out["bourse_french_tech"].outcome == "SOURCE_UNVERIFIED"
    assert out["eic_accelerator"].outcome == "NOT_ELIGIBLE"          # TRL 4 < 6
    assert out["jei"].outcome == "INFO_MISSING"                       # R&D ratio not provided
    assert out["acre"].outcome == "INFO_MISSING"                      # 60-day window passed
    assert out["arce"].outcome == "INFO_MISSING"                      # inherits ACRE
    assert any("days_since_activity_start is 635" in a.text for a in out["acre"].actions)


def test_human_correction_changes_outcome():
    """The checkpoint story: founder supplies missing facts, results update."""
    p = demo_profile()
    fixed = p.with_value("rd_expense_ratio", 0.22).with_value("founder_obtained_acre_for_this_company", True)
    out = assess_all(load_programmes(), fixed, as_of=AS_OF)
    assert out["jei"].outcome == "PRELIMINARY_MATCH"
    assert out["acre"].outcome == "PRELIMINARY_MATCH" and out["arce"].outcome == "PRELIMINARY_MATCH"
    assert out["jei"].requirements[5].conditions[0].actual_provenance == "founder_corrected"
    low = assess_all(load_programmes(), p.with_value("rd_expense_ratio", 0.15), as_of=AS_OF)
    assert low["jei"].outcome == "NOT_ELIGIBLE"


def test_engine_does_not_import_llm():
    import app.eligibility.engine as eng
    import app.eligibility.profile as prof
    for mod in (eng, prof):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "app.llm" not in src and "from ..llm" not in src
