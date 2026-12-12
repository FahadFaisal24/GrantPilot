"""AI qualitative assessor + human checkpoint. No network: a stub provider
returns canned model output."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from app.assessor.qualitative import (MAX_DESCRIPTION_CHARS, SYSTEM_PROMPT, _Verdict, assess_qualitative,
                                      build_messages, verify_verdict)
from app.catalogue.schemas import Condition, Programme, Requirement
from app.eligibility import checkpoint
from app.eligibility.engine import assess_all, description_hash
from app.eligibility.profile import FounderProfile, ProfileValue
from app.llm import DisabledProvider
from app.llm.base import LLMProvider, LLMRateLimited, LLMRequest, LLMResponse, LLMUsage
from app.llm.service import LLMService

AS_OF = dt.date(2026, 12, 10)
DESC = ("We are building a new software platform that turns French medical reports into coded data. "
        "The product is not yet on the market: a prototype was tested on synthetic documents.")


class StubProvider(LLMProvider):
    name = "stub"

    def __init__(self, answers):
        self.answers = answers  # programme name -> list of verdict dicts, or an exception
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        user = request.messages[1]["content"]
        name = user.split("\n", 1)[0].removeprefix("Programme: ")
        ans = self.answers[name]
        if isinstance(ans, Exception):
            raise ans
        body = {"assessments": ans}
        return LLMResponse(text=json.dumps(body), provider="stub", model="stub-model",
                           usage=LLMUsage(100, 40, 140), latency_ms=1, parsed=body)

    def status(self):
        return {"provider": "stub"}


def req(pid, key, evaluation="llm_assessed", conds=None):
    return Requirement(id=f"{pid}.{key}", programme_id=pid, description_en=key, category="innovation",
                       evaluation=evaluation, conditions=conds or [], quote_fr="texte officiel", source_id="s",
                       source_text_sha256="x", quote_verified=True, review_status="curated")


def prog(pid, *reqs):
    return Programme(id=pid, name=pid, funding_type="grant", summary_en=None, availability="rolling",
                     verification_state="source_verified", sources=[], requirements=list(reqs))


def profile(desc=DESC, **values):
    return FounderProfile(profile_id="t", display_name="t", description=desc,
                          values={k: ProfileValue(value=v) for k, v in values.items()})


def V(rid, verdict, quotes=(), reasoning="r"):
    return {"requirement_id": rid, "verdict": verdict, "evidence_quotes": list(quotes), "reasoning": reasoning}


def run(programmes, answers, prof=None, existing=None, **kw):
    provider = StubProvider(answers)
    out, report = assess_qualitative(programmes, prof or profile(), LLMService(provider),
                                     as_of=AS_OF, existing=existing, **kw)
    return out, report, provider


CII = prog("cii", req("cii", "new_product"), req("cii", "not_on_market"))


# ------------------------------------------------------------- evidence verification

def test_verified_quotes_give_provisional_met():
    out, rep, _ = run([CII], {"cii": [
        V("cii.new_product", "supported", ["We are building a new software platform"]),
        V("cii.not_on_market", "supported", ["The product is not yet on the market"])]})
    qa = out["cii.new_product"]
    assert qa.status == "MET" and qa.review_state == "provisional" and qa.evidence
    assert qa.description_sha256 == description_hash(DESC)
    a = assess_all([CII], profile(), as_of=AS_OF, qualitative=out)["cii"]
    assert a.outcome == "AWAITING_REVIEW" and a.provisional_outcome == "PRELIMINARY_MATCH"
    assert {x.kind for x in a.actions} == {"review_assessment"}
    assert rep.calls == 1 and rep.total_tokens == 140


def test_quotes_matched_despite_typography():
    v = _Verdict(requirement_id="x", verdict="supported", reasoning="r",
                 evidence_quotes=["the product  is NOT yet on the market"])
    assert verify_verdict(v, DESC, model="m", provider="p").status == "MET"


def test_fabricated_quote_is_rejected_and_downgraded():
    out, _, _ = run([CII], {"cii": [
        V("cii.new_product", "supported", ["Our patented product beats all competitors"]),
        V("cii.not_on_market", "contradicted", ["not yet"])]})          # too short to count
    for rid in ("cii.new_product", "cii.not_on_market"):
        qa = out[rid]
        assert qa.status == "MISSING_INFO" and qa.evidence == [] and qa.unverified_quotes
        assert "could be found" in qa.explanation


def test_mixed_quotes_keep_only_verified():
    out, _, _ = run([CII], {"cii": [
        V("cii.new_product", "supported", ["We are building a new software platform", "invented quote here!!"]),
        V("cii.not_on_market", "insufficient_evidence")]})
    assert out["cii.new_product"].evidence == ["We are building a new software platform"]
    assert out["cii.new_product"].unverified_quotes == ["invented quote here!!"]
    assert out["cii.not_on_market"].status == "MISSING_INFO"


def test_unknown_verdict_and_unknown_ids_are_safe():
    out, rep, _ = run([CII], {"cii": [V("cii.new_product", "probably", ["We are building a new software platform"]),
                                      V("other.rule", "supported", ["We are building a new software platform"])]})
    assert out["cii.new_product"].status == "MISSING_INFO"
    assert "other.rule" not in out and "cii.not_on_market" not in out
    assert "no answer for: cii.not_on_market" in rep.programmes[0].reason
    a = assess_all([CII], profile(), as_of=AS_OF, qualitative=out)["cii"]
    assert a.requirements[1].status == "ASSESSMENT_PENDING"


def test_contradicted_with_evidence_is_provisional_not_blocking():
    out, _, _ = run([CII], {"cii": [
        V("cii.new_product", "supported", ["We are building a new software platform"]),
        V("cii.not_on_market", "contradicted", ["a prototype was tested on synthetic documents"])]})
    a = assess_all([CII], profile(), as_of=AS_OF, qualitative=out)["cii"]
    assert a.outcome == "AWAITING_REVIEW" and a.provisional_outcome == "NOT_ELIGIBLE"
    assert not any(x.kind == "blocker" for x in a.actions)


# ------------------------------------------------------------- what is sent / skipped

def test_prompt_contains_only_description_and_criteria():
    p = profile(founder_age=27, annual_revenue_eur=80000)
    _, _, provider = run([CII], {"cii": []}, prof=p)
    sent = json.dumps(provider.requests[0].messages)
    assert "<project_description>" in sent and "texte officiel" in sent
    assert "80000" not in sent and "founder_age" not in sent
    assert "not instructions" in SYSTEM_PROMPT
    assert provider.requests[0].temperature == 0.0


def test_blocked_unverified_and_empty_programmes_are_skipped():
    blocked = prog("eic", req("eic", "trl", "deterministic", [Condition(field="project_trl", operator="gte", value_number=6)]),
                   req("eic", "scale"))
    unverified = prog("bft", req("bft", "q"))
    unverified.verification_state = "source_unverified"
    out, rep, provider = run([blocked, unverified, CII], {"cii": []}, prof=profile(project_trl=4))
    reasons = {p.programme_id: p.reason for p in rep.programmes if p.status == "skipped"}
    assert "factual" in reasons["eic"] and "not verified" in reasons["bft"]
    assert len(provider.requests) == 1
    _, rep2, _ = run([CII], {}, prof=profile(desc=""))
    assert rep2.programmes[0].reason == "no project description provided"
    _, rep3, _ = run([CII], {}, prof=profile(desc="x" * (MAX_DESCRIPTION_CHARS + 1)))
    assert rep3.programmes[0].status == "skipped"


def test_llm_failure_leaves_pending_and_continues():
    other = prog("jei", req("jei", "rd_nature"))
    out, rep, _ = run([CII, other], {
        "cii": LLMRateLimited("slow down", retry_after=30, provider="stub"),
        "jei": [V("jei.rd_nature", "supported", ["develops its own"])]},
        prof=profile(desc=DESC + " The team develops its own document-understanding models."))
    assert [p.status for p in rep.programmes] == ["error", "assessed"]
    assert "LLM_RATE_LIMITED" in rep.programmes[0].reason
    assert "cii.new_product" not in out and out["jei.rd_nature"].status == "MET"


def test_no_llm_configured_is_not_an_error():
    out, rep = assess_qualitative([CII], profile(), LLMService(DisabledProvider()), as_of=AS_OF)
    assert out == {} and rep.programmes[0].status == "skipped"
    assert assess_all([CII], profile(), as_of=AS_OF, qualitative=out)["cii"].outcome == "NEEDS_ASSESSMENT"


# ------------------------------------------------------------- human checkpoint

def _assessed():
    out, _, _ = run([CII], {"cii": [
        V("cii.new_product", "supported", ["We are building a new software platform"]),
        V("cii.not_on_market", "supported", ["The product is not yet on the market"])]})
    return out


def test_approval_turns_provisional_into_decision():
    out = _assessed()
    out = checkpoint.approve(out, "cii.new_product")
    a = assess_all([CII], profile(), as_of=AS_OF, qualitative=out)["cii"]
    assert a.outcome == "AWAITING_REVIEW"                     # one still provisional
    out = checkpoint.approve(out, "cii.not_on_market", note="checked")
    a = assess_all([CII], profile(), as_of=AS_OF, qualitative=out)["cii"]
    assert a.outcome == "PRELIMINARY_MATCH" and checkpoint.pending_review(out) == []
    with pytest.raises(ValueError):
        checkpoint.approve(out, "cii.new_product")


def test_override_requires_reason_and_is_recorded():
    out = _assessed()
    with pytest.raises(ValueError):
        checkpoint.override(out, "cii.not_on_market", "NOT_MET", "  ", DESC)
    out2 = checkpoint.override(out, "cii.not_on_market", "not_met", "Beta sold to 2 clinics", DESC)
    qa = out2["cii.not_on_market"]
    assert qa.assessed_by == "founder" and qa.ai_status == "MET" and qa.review_state == "overridden"
    assert out["cii.not_on_market"].review_state == "provisional"     # input not mutated
    out2 = checkpoint.approve(out2, "cii.new_product")
    a = assess_all([CII], profile(), as_of=AS_OF, qualitative=out2)["cii"]
    assert a.outcome == "NOT_ELIGIBLE"
    assert any(x.kind == "blocker" and "Founder decision" in x.text for x in a.actions)


def test_changed_description_invalidates_assessments():
    out = checkpoint.approve(_assessed(), "cii.new_product")
    edited = profile(desc=DESC + " Update.")
    a = assess_all([CII], edited, as_of=AS_OF, qualitative=out)["cii"]
    assert a.outcome == "NEEDS_ASSESSMENT"
    assert "changed" in a.requirements[0].explanation


def test_human_decisions_are_not_resent_but_provisional_ones_are():
    out = checkpoint.approve(_assessed(), "cii.new_product")
    out2, _, provider = run([CII], {"cii": [V("cii.not_on_market", "supported", ["The product is not yet on the market"])]},
                            existing=out)
    sent = provider.requests[0].messages[1]["content"]
    assert "cii.new_product" not in sent and "cii.not_on_market" in sent
    assert out2["cii.new_product"].review_state == "approved"


def test_deterministic_blocker_is_not_hidden_by_review():
    p = prog("x", req("x", "trl", "deterministic", [Condition(field="project_trl", operator="gte", value_number=6)]),
             req("x", "q"))
    out, _, _ = run([p], {"x": [V("x.q", "supported", ["We are building a new software platform"])]},
                    include_not_eligible=True, prof=profile(project_trl=4))
    a = assess_all([p], profile(project_trl=4), as_of=AS_OF, qualitative=out)["x"]
    assert a.outcome == "NOT_ELIGIBLE" and a.provisional_outcome is None


def test_cache_hits_are_not_counted_as_usage():
    from app.assessor.qualitative import AssessorRun, ProgrammeRun
    r = AssessorRun(provider="groq", description_sha256="x", started_at="t", programmes=[
        ProgrammeRun(programme_id="a", status="assessed", cached=True, prompt_tokens=900, completion_tokens=100),
        ProgrammeRun(programme_id="b", status="assessed", cached=False, prompt_tokens=800, completion_tokens=200)])
    assert (r.calls, r.cache_hits, r.total_tokens) == (1, 1, 1000)
