"""Adviser meeting brief (e.g. a Bpifrance or Initiative France appointment).
Deterministic: built only from the confirmed snapshot, no LLM."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ..catalogue.schemas import FIELD_SPECS, Programme
from .dates import KeyDateItem, key_dates
from .ranking import NOTE, RankedProgramme, rank

PROVENANCE = {"founder_declared": "declared", "founder_corrected": "corrected by founder",
              "derived": "calculated", "document_extracted": "from a document"}


class Fact(BaseModel):
    label: str
    value: str
    provenance: str
    personal: bool = False  # founder's own situation (age, benefits...), not the company's


class ProgrammePoint(BaseModel):
    programme_id: str
    name: str
    status: str
    why: list[str]
    to_do: list[str]
    questions: list[str]
    next_steps: list[str]


class Brief(BaseModel):
    company: str
    synthetic: bool
    as_of: str
    snapshot_sha256: str
    description: str
    facts: list[Fact]
    discuss: list[ProgrammePoint]
    not_pursued: list[ProgrammePoint]
    key_dates: list[KeyDateItem]
    ranking: list[RankedProgramme]
    ranking_note: str = NOTE


def fmt_value(field: str, value: Any) -> str:
    ftype, _, hi, _ = FIELD_SPECS[field]
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if ftype == "number" and hi == 1:
        return f"{float(value) * 100:g}%"
    if ftype == "number":
        v = float(value)
        return f"{v:,.0f}".replace(",", " ") if v.is_integer() else f"{v:g}"
    return str(value)


def _strip(text: str) -> str:
    for p in ("Provide: ", "Next step: ", "Confirm with an accountant/adviser: ",
              "Check in the official rules or with the programme team: ", "To assess from your project description: "):
        if text.startswith(p):
            return text[len(p):]
    return text


def build_brief(snapshot: dict[str, Any], snapshot_sha: str, programmes: list[Programme]) -> Brief:
    profile = snapshot["profile"]
    results = snapshot["results"]
    ranking = rank(results, programmes)
    facts = [Fact(label=FIELD_SPECS[k][3], value=fmt_value(k, v["value"]), provenance=PROVENANCE.get(v["provenance"], v["provenance"]),
                  personal=k.startswith("founder_"))
             for k, v in sorted(profile["values"].items(), key=lambda kv: list(FIELD_SPECS).index(kv[0]))]
    discuss, not_pursued = [], []
    for r in ranking:
        a = results[r.programme_id]
        acts = a["actions"]
        point = ProgrammePoint(
            programme_id=r.programme_id, name=r.programme_name, status=r.tier_label, why=r.reasons,
            to_do=[_strip(x["text"]) for x in acts if x["kind"] in ("provide_info", "qualitative_check")],
            questions=[f"Can you confirm: {_strip(x['text'])}" for x in acts if x["kind"] == "expert_check"],
            next_steps=[_strip(x["text"]) for x in acts if x["kind"] == "next_step"])
        if r.outcome == "SOURCE_UNVERIFIED":
            point.questions = ["We could not access the official page: what are the current eligibility rules, "
                               "amounts and dates?"]
            not_pursued.append(point)
        elif r.outcome == "NOT_ELIGIBLE":
            point.why = [x["text"] for x in acts if x["kind"] == "blocker"] or r.reasons
            point.questions = ["Is there another track or a later call we could qualify for?"]
            not_pursued.append(point)
        else:
            discuss.append(point)
    return Brief(company=profile["display_name"], synthetic=profile.get("synthetic", False), as_of=snapshot["as_of"],
                 snapshot_sha256=snapshot_sha, description=profile.get("description", ""), facts=facts,
                 discuss=discuss, not_pursued=not_pursued, key_dates=key_dates(snapshot, programmes), ranking=ranking)
