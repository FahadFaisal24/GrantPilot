"""Response payloads shared by the FastAPI routes and the in-browser build (no FastAPI import)."""
from __future__ import annotations

from ..catalogue.schemas import FIELD_SPECS, OPERATORS_BY_TYPE, Programme


def catalogue_list(programmes: list[Programme]) -> list[dict]:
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


def find_programme(programmes: list[Programme], programme_id: str) -> Programme | None:
    return next((p for p in programmes if p.id == programme_id), None)


def profile_fields() -> list[dict]:
    return [{"name": n, "type": t, "min": lo, "max": hi, "description": d, "operators": OPERATORS_BY_TYPE[t]}
            for n, (t, lo, hi, d) in FIELD_SPECS.items()]
