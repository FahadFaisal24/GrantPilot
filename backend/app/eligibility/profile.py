"""Founder/company profile: typed values with provenance.

Every value records where it came from, so assessments can show the founder
which of their own statements a conclusion depends on.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from ..catalogue.schemas import FIELD_SPECS

Provenance = Literal["founder_declared", "document_extracted", "derived", "founder_corrected"]


class ProfileValue(BaseModel):
    value: Any
    provenance: Provenance = "founder_declared"
    evidence: str | None = None  # e.g. verbatim snippet from an uploaded document

    @model_validator(mode="after")
    def _not_none(self) -> "ProfileValue":
        if self.value is None:
            raise ValueError("use absence of the field for unknown values, not null")
        return self


class FounderProfile(BaseModel):
    profile_id: str
    display_name: str
    description: str = ""  # free text used later for llm_assessed requirements
    values: dict[str, ProfileValue] = Field(default_factory=dict)
    synthetic: bool = False

    @model_validator(mode="after")
    def _typed(self) -> "FounderProfile":
        for name, pv in self.values.items():
            if name not in FIELD_SPECS:
                raise ValueError(f"unknown profile field '{name}'")
            pv.value = coerce(name, pv.value)
        return self

    def get(self, name: str) -> ProfileValue | None:
        return self.values.get(name)

    def with_value(self, name: str, value: Any, provenance: Provenance = "founder_corrected",
                   evidence: str | None = None) -> "FounderProfile":
        """Return a copy with one value set (used for human corrections)."""
        new = self.model_copy(deep=True)
        new.values[name] = ProfileValue(value=coerce(name, value), provenance=provenance, evidence=evidence)
        return new


def coerce(name: str, value: Any) -> Any:
    ftype, lo, hi, _ = FIELD_SPECS[name]
    if ftype == "number":
        if isinstance(value, bool):
            raise ValueError(f"'{name}' expects a number, got a boolean")
        v = float(value)
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f"'{name}' = {v} outside [{lo}, {hi}]")
        return v
    if ftype == "date":
        return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))
    if ftype == "bool":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("true", "yes", "oui", "1"):
            return True
        if s in ("false", "no", "non", "0"):
            return False
        raise ValueError(f"'{name}' expects true/false, got {value!r}")
    return str(value).strip()


def with_derived(profile: FounderProfile, as_of: dt.date) -> FounderProfile:
    """Add derived values (company age) without overwriting declared ones."""
    p = profile.model_copy(deep=True)
    reg = p.get("company_registration_date")
    if reg is not None:
        days = (as_of - reg.value).days
        why = f"from registration date {reg.value.isoformat()} as of {as_of.isoformat()}"
        if days >= 0 and "company_age_years" not in p.values:
            p.values["company_age_years"] = ProfileValue(value=round(days / 365.25, 2), provenance="derived", evidence=why)
        if days >= 0 and "days_since_activity_start" not in p.values:
            p.values["days_since_activity_start"] = ProfileValue(value=float(days), provenance="derived", evidence=why)
    return p
