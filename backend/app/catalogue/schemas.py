"""Catalogue data contracts (v2).

Requirement logic:
- A requirement holds a list of `conditions` that must ALL hold (AND).
- Requirements sharing a `group_id` with group_logic "any" form an OR-group:
  the group is satisfied if ANY member requirement is satisfied
  (e.g. ACRE "vous devez être dans l'une des situations suivantes").
- Requirements without a group_id are individually mandatory.

FIELD_SPECS is the closed, typed vocabulary of founder-profile fields the
deterministic eligibility engine understands.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

FieldType = Literal["number", "date", "bool", "text"]

# name: (type, min, max, description)
FIELD_SPECS: dict[str, tuple[FieldType, float | None, float | None, str]] = {
    # company
    "company_age_years": ("number", 0, 100, "Years since company registration"),
    "company_registration_date": ("date", None, None, "Company registration date"),
    "days_since_activity_start": ("number", 0, None, "Days since activity start / registration (derived)"),
    "company_not_yet_created": ("bool", None, None, "Project holder has not yet registered the company"),
    "employees": ("number", 0, None, "Headcount"),
    "annual_revenue_eur": ("number", 0, None, "Annual turnover (EUR)"),
    "balance_sheet_total_eur": ("number", 0, None, "Balance sheet total (EUR)"),
    "rd_expense_ratio": ("number", 0, 1, "R&D expenses / total deductible expenses (fraction)"),
    "located_in_france": ("bool", None, None, "Registered office/establishment in France"),
    "region": ("text", None, None, "French region of the registered office"),
    "legal_form": ("text", None, None, "Legal form (SAS, SASU, SARL, EURL, EI, micro-entreprise...)"),
    "capital_held_by_eligible_holders_ratio": ("number", 0, 1, "Share of capital held by natural persons or other eligible holders (fraction)"),
    "is_new_activity_not_restructuring": ("bool", None, None, "Genuinely new activity, not a merger/restructuring/extension/takeover"),
    "subject_to_real_tax_regime": ("bool", None, None, "Subject to IS or IR under a real (normal or simplified) regime"),
    "business_in_qpv": ("bool", None, None, "Business located in a priority urban neighbourhood (QPV)"),
    "business_in_zfrr": ("bool", None, None, "Business located in a ZFRR / ZFRR+ rural revitalisation zone"),
    "member_state_eu_or_associated": ("bool", None, None, "Established in an EU member state or Horizon Europe associated country"),
    "project_trl": ("number", 1, 9, "Technology readiness level"),
    "has_business_plan": ("bool", None, None, "Founder has a written business plan with financial forecast"),
    # founder
    "founder_age": ("number", 0, 120, "Founder age (years)"),
    "founder_recognised_disabled": ("bool", None, None, "Founder holds an official disability recognition"),
    "founder_registered_job_seeker": ("bool", None, None, "Founder registered as job seeker with France Travail"),
    "founder_receives_are": ("bool", None, None, "Founder receives unemployment benefit ARE (or ASP)"),
    "founder_unpaid_job_seeker_6_of_18_months": ("bool", None, None, "Unpaid job seeker registered >6 of the last 18 months"),
    "founder_receives_rsa_or_ass": ("bool", None, None, "Founder receives RSA or ASS"),
    "founder_receives_prepare": ("bool", None, None, "Founder receives PreParE"),
    "founder_has_cape_contract": ("bool", None, None, "Founder is without employment and signed a Cape contract"),
    "founder_taking_over_insolvent_employer": ("bool", None, None, "Founder is (ex-)employee taking over a company in insolvency proceedings"),
    "founder_had_acre_last_3_years": ("bool", None, None, "Founder received ACRE in the previous 3 years for an earlier activity"),
    "founder_obtained_acre_for_this_company": ("bool", None, None, "Founder already applied for and obtained ACRE for this company"),
    "founder_has_effective_control": ("bool", None, None, "Founder exercises effective control of the company (ACRE definition)"),
}
PROFILE_FIELDS = {k: v[3] for k, v in FIELD_SPECS.items()}

OPERATORS_BY_TYPE: dict[str, tuple[str, ...]] = {
    "number": ("lt", "lte", "gt", "gte", "eq", "neq"),
    "date": ("lt", "lte", "gt", "gte"),
    "bool": ("is_true", "is_false"),
    "text": ("eq", "neq", "in", "not_in"),
}

Category = Literal[
    "applicant", "company_age", "location", "size", "financial", "ownership",
    "innovation", "project", "timing", "exclusion", "procedure", "other",
]
Evaluation = Literal["deterministic", "llm_assessed", "expert_review"]
Operator = Literal["lt", "lte", "gt", "gte", "eq", "neq", "in", "not_in", "is_true", "is_false"]
FundingType = Literal[
    "grant", "honour_loan", "loan", "tax_credit", "tax_status", "social_exemption",
    "benefit_conversion", "competition", "equity_or_blended", "other",
]
Availability = Literal["open", "closed", "upcoming", "rolling", "unknown"]
ReviewStatus = Literal["draft", "curated", "validated", "rejected"]


class Condition(BaseModel):
    field: str
    operator: Operator
    value_number: float | None = None
    value_text: str | None = None
    value_date: str | None = None  # ISO YYYY-MM-DD

    @model_validator(mode="after")
    def _typed(self) -> "Condition":
        if self.field not in FIELD_SPECS:
            raise ValueError(f"unknown profile field '{self.field}'")
        ftype, lo, hi, _ = FIELD_SPECS[self.field]
        if self.operator not in OPERATORS_BY_TYPE[ftype]:
            raise ValueError(f"operator '{self.operator}' not valid for {ftype} field '{self.field}'")
        if ftype == "number":
            if self.value_number is None:
                raise ValueError(f"'{self.field}' needs value_number")
            if (lo is not None and self.value_number < lo) or (hi is not None and self.value_number > hi):
                raise ValueError(f"'{self.field}' value {self.value_number} outside [{lo}, {hi}]")
        elif ftype == "date":
            import datetime as _dt
            if not self.value_date:
                raise ValueError(f"'{self.field}' needs value_date (YYYY-MM-DD)")
            _dt.date.fromisoformat(self.value_date)
        elif ftype == "text" and not self.value_text:
            raise ValueError(f"'{self.field}' needs value_text")
        return self


# ---- LLM output contract (extraction drafts) ------------------------------
# Enumerated fields are plain strings on purpose: the provider's schema check
# rejects the whole response for a single out-of-list value. They are
# normalised in extract.postprocess.

class ExtractedRequirement(BaseModel):
    description_en: str
    category: str
    evaluation: str
    profile_field: str | None
    operator: str | None
    value_number: float | None
    value_text: str | None
    quote_fr: str = Field(description="Exact verbatim substring of the source text supporting this requirement")


class ExtractedChunk(BaseModel):
    programme_name: str
    funding_type: str
    summary_en: str
    availability: str
    availability_quote: str | None
    deadline_iso: str | None
    deadline_quote: str | None
    amount_quote: str | None
    requirements: list[ExtractedRequirement]


# ---- Stored catalogue records ---------------------------------------------

class Requirement(BaseModel):
    id: str
    programme_id: str
    description_en: str
    category: Category
    evaluation: Evaluation
    conditions: list[Condition] = []
    scheme: str | None = None
    group_id: str | None = None
    group_logic: Literal["all", "any"] = "all"
    group_label: str | None = None
    depends_on_programme: str | None = None  # outcome taken from another programme's assessment
    quote_fr: str
    source_id: str
    source_text_sha256: str
    quote_verified: bool
    review_status: ReviewStatus = "draft"
    curation_rationale: str | None = None
    reviewer_note: str | None = None
    extraction_note: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "Requirement":
        if self.evaluation == "deterministic" and not (self.conditions or self.depends_on_programme):
            raise ValueError(f"{self.id}: deterministic requirement needs at least one condition")
        if self.evaluation != "deterministic" and self.conditions:
            raise ValueError(f"{self.id}: only deterministic requirements carry conditions")
        return self


class KeyDate(BaseModel):
    """A dated fact quoted verbatim from an official source (never inferred)."""
    date: str                     # ISO YYYY-MM-DD
    kind: Literal["deadline", "scheme_end"]
    label_en: str
    quote_fr: str
    source_id: str
    relevant_if: Optional["Condition"] = None   # e.g. only for companies not yet created

    @field_validator("date")
    @classmethod
    def _iso(cls, v: str) -> str:
        dt.date.fromisoformat(v)
        return v


class SourceRef(BaseModel):
    source_id: str
    url: str
    authority: str
    retrieved_at: str | None
    text_sha256: str | None
    capture: str | None
    available: bool
    access_note: str | None = None
    page_verified_date_quote: str | None = None


class Programme(BaseModel):
    id: str
    name: str
    scheme_scope: str | None = None
    funding_type: FundingType | None
    summary_en: str | None
    availability: Availability
    availability_quote: str | None = None
    deadline_iso: str | None = None
    deadline_quote: str | None = None
    amount_quote: str | None = None
    benefit_en: str | None = None
    verification_state: Literal["source_verified", "source_unverified"]
    sources: list[SourceRef]
    requirements: list[Requirement]
    rejected_candidates: list[dict] = []
    known_limitations: list[str] = []
    key_dates: list[KeyDate] = []
    catalogue_version: int = 1
    review_status: ReviewStatus = "draft"
    extraction: dict = {}
