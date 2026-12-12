"""Deterministic, explainable ranking of programmes (no LLM).

Programmes are NOT ranked by amount: amounts are not comparable across a tax
credit, a zero-rate loan, a social-contribution exemption and a grant, and
several official amounts are not machine-readable. The ranking orders by how
close the founder is to a confirmed match and how much work remains.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ..catalogue.schemas import Programme

TIERS = {  # outcome -> (tier, label)
    "PRELIMINARY_MATCH": (1, "Preliminary match"),
    "AWAITING_REVIEW": (2, "Awaiting review"),
    "INFO_MISSING": (2, "Information missing"),
    "NEEDS_ASSESSMENT": (3, "Needs assessment"),
    "SOURCE_UNVERIFIED": (4, "Official source not verified"),
    "NOT_ELIGIBLE": (5, "Not eligible on the facts given"),
}
AVAILABILITY = {"open": (0, "open now"), "rolling": (0, "can be requested at any time"),
                "unknown": (1, "dates unknown: check the official site"), "closed": (2, "currently closed")}
NOTE = ("Ranked by closeness to a confirmed match and remaining work, not by amount: amounts are not "
        "comparable across tax credits, loans, exemptions and grants.")


class RankedProgramme(BaseModel):
    rank: int
    programme_id: str
    programme_name: str
    outcome: str
    tier: int
    tier_label: str
    open_items: int
    blockers: int
    reasons: list[str]
    recommended: bool  # worth discussing with an adviser now


def rank(results: dict[str, dict[str, Any]], programmes: list[Programme]) -> list[RankedProgramme]:
    by_id = {p.id: p for p in programmes}
    rows = []
    for pid, a in results.items():
        prog = by_id.get(pid)
        tier, label = TIERS[a["outcome"]]
        acts = a["actions"]
        count = lambda *kinds: sum(x["kind"] in kinds for x in acts)  # noqa: E731
        blockers = count("blocker")
        missing = count("provide_info")
        qualitative = count("qualitative_check", "review_assessment")
        expert = count("expert_check")
        open_items = missing + qualitative + expert
        avail_rank, avail_text = AVAILABILITY.get(prog.availability if prog else "unknown", (1, "unknown"))
        validated, total = a["human_validated_rules"], a["total_rules"]

        reasons = [a["summary"]]
        if blockers:
            reasons.append(f"{blockers} blocking condition(s)")
        if missing:
            reasons.append(f"{missing} fact(s) still missing")
        if qualitative:
            reasons.append(f"{qualitative} qualitative criterion/criteria not yet decided")
        if expert:
            reasons.append(f"{expert} point(s) to confirm with a professional")
        if prog:
            reasons.append(f"Availability: {avail_text}")
        if total:
            reasons.append(f"Rules checked by a person: {validated}/{total}")
        sort_key = (tier, blockers, open_items, avail_rank, -(validated / total if total else 0), a["programme_name"])
        rows.append((sort_key, RankedProgramme(
            rank=0, programme_id=pid, programme_name=a["programme_name"], outcome=a["outcome"], tier=tier,
            tier_label=label, open_items=open_items, blockers=blockers, reasons=reasons,
            recommended=tier <= 3)))
    rows.sort(key=lambda r: r[0])
    out = []
    for i, (_, r) in enumerate(rows, start=1):
        r.rank = i
        out.append(r)
    return out
