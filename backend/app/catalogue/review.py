"""Human review of catalogue rules (shared by the CLI and the API).

Decisions are written to catalogue/programmes/<id>.json and appended to
catalogue/review_log.jsonl. The reviewer label comes from the
GRANTPILOT_REVIEWER environment variable (default "human_reviewer"); no
OS username or other personal data is recorded.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .ingest import CATALOGUE_DIR
from .schemas import Programme

PROG_DIR = CATALOGUE_DIR / "programmes"
LOG = CATALOGUE_DIR / "review_log.jsonl"
STATUSES = ("validated", "rejected", "curated")


class ReviewError(ValueError):
    pass


def reviewer() -> str:
    return os.getenv("GRANTPILOT_REVIEWER", "human_reviewer").strip() or "human_reviewer"


def _save(path: Path, prog: Programme) -> None:
    statuses = {r.review_status for r in prog.requirements}
    prog.review_status = "validated" if statuses and statuses <= {"validated", "rejected"} else (
        "curated" if prog.review_status == "validated" else prog.review_status)
    path.write_text(prog.model_dump_json(indent=2) + "\n", encoding="utf-8")


def _log(log: Path, req_id: str, before: str, after: str, note: str | None, via: str) -> None:
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "reviewer": reviewer(), "via": via, "action": "set_status",
                             "requirement_id": req_id, "before": before, "after": after, "note": note},
                            ensure_ascii=False) + "\n")


def set_status(req_id: str, status: str, note: str | None = None, *, via: str = "cli",
               prog_dir: Path = PROG_DIR, log: Path = LOG) -> tuple[str, str]:
    if status not in STATUSES:
        raise ReviewError(f"status must be one of {STATUSES}")
    note = (note or "").strip() or None
    if status == "rejected" and not note:
        raise ReviewError("rejecting a rule needs a short reason")
    for path in sorted(prog_dir.glob("*.json")):
        prog = Programme.model_validate_json(path.read_text(encoding="utf-8"))
        for r in prog.requirements:
            if r.id == req_id:
                before = r.review_status
                r.review_status = status  # type: ignore[assignment]
                r.reviewer_note = note if note else (None if status == "curated" else r.reviewer_note)
                _save(path, prog)
                _log(log, req_id, before, status, note, via)
                return before, status
    raise ReviewError(f"requirement not found: {req_id}")
