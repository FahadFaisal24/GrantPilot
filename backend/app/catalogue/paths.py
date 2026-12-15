"""Catalogue locations. Dependency-free, so the runtime (including the in-browser build) can import it
without the ingestion stack (httpx, BeautifulSoup, pypdf)."""
from __future__ import annotations

from pathlib import Path

CATALOGUE_DIR = Path(__file__).resolve().parents[2] / "catalogue"
SNAPSHOT_DIR = CATALOGUE_DIR / "snapshots"
