"""Load the built catalogue (catalogue/programmes/*.json)."""
from __future__ import annotations

from pathlib import Path

from .ingest import CATALOGUE_DIR
from .schemas import Programme

PROGRAMMES_DIR = CATALOGUE_DIR / "programmes"


def load_programmes(directory: Path = PROGRAMMES_DIR) -> list[Programme]:
    return [Programme.model_validate_json(p.read_text(encoding="utf-8"))
            for p in sorted(directory.glob("*.json"))]
