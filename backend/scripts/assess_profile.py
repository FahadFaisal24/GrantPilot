"""Assess a profile: deterministic engine, optional AI qualitative assessor,
and the human review checkpoint.

Usage (from backend/):
  python scripts/assess_profile.py [profile.json] [--as-of YYYY-MM-DD] [--set field=value ...]
         [--qualitative] [--approve REQ_ID ...] [--override REQ_ID=STATUS:reason ...] [--detail]

  --qualitative   run the AI assessor (uses LLM_PROVIDER from backend/.env)
  --approve       accept a provisional AI assessment
  --override      replace it with your own decision (STATUS: MET, NOT_MET, MISSING_INFO, NEEDS_EXPERT)

Assessments are saved (gitignored) in data/assessments/<profile_id>.json.
Default profile: demo/lumora_profile.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.catalogue.store import load_programmes  # noqa: E402
from app.config import DATA_DIR, Settings  # noqa: E402
from app.eligibility import checkpoint  # noqa: E402
from app.eligibility.engine import QualitativeAssessment, assess_all  # noqa: E402
from app.eligibility.profile import FounderProfile  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent
ICON = {"MET": "✓", "NOT_MET": "✗", "MISSING_INFO": "?", "NEEDS_EXPERT": "⚑", "ASSESSMENT_PENDING": "…"}


def load_assessments(path: Path) -> dict[str, QualitativeAssessment]:
    if not path.exists():
        return {}
    return {k: QualitativeAssessment.model_validate(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}


def save_assessments(path: Path, data: dict[str, QualitativeAssessment]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: v.model_dump() for k, v in data.items()}, ensure_ascii=False, indent=2),
                    encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("profile", nargs="?", default=str(BACKEND / "demo" / "lumora_profile.json"))
    ap.add_argument("--as-of", default=None)
    ap.add_argument("--set", action="append", default=[], help="field=value correction")
    ap.add_argument("--qualitative", action="store_true", help="run the AI qualitative assessor")
    ap.add_argument("--approve", action="append", default=[], help="requirement id to approve")
    ap.add_argument("--override", action="append", default=[], help="REQ_ID=STATUS:reason")
    ap.add_argument("--detail", action="store_true")
    args = ap.parse_args()

    raw = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    raw.pop("_note", None)
    profile = FounderProfile.model_validate(raw)
    for pair in args.set:
        k, _, v = pair.partition("=")
        profile = profile.with_value(k, v)
    as_of = dt.date.fromisoformat(args.as_of) if args.as_of else dt.date.today()
    programmes = load_programmes()
    store = DATA_DIR / "assessments" / f"{profile.profile_id}.json"
    qual = load_assessments(store)

    if args.qualitative:
        from app.assessor.qualitative import assess_qualitative
        from app.llm import build_service
        qual, run = assess_qualitative(programmes, profile, build_service(Settings.from_env()),
                                       as_of=as_of, existing=qual)
        print(f"AI assessor via {run.provider}: {run.calls} API call(s), {run.cache_hits} cache hit(s), "
              f"{run.total_tokens} tokens used")
        for p in run.programmes:
            extra = f" [{p.model}{', cached' if p.cached else ''}]" if p.model else ""
            print(f"  {p.status:8s} {p.programme_id}{extra}" + (f" — {p.reason}" if p.reason else ""))
        print()
    for rid in args.approve:
        qual = checkpoint.approve(qual, rid)
    for item in args.override:
        rid, _, rest = item.partition("=")
        status, _, note = rest.partition(":")
        qual = checkpoint.override(qual, rid, status, note, profile.description)
    if args.qualitative or args.approve or args.override:
        save_assessments(store, qual)

    results = assess_all(programmes, profile, as_of=as_of, qualitative=qual)
    print(f"Profile: {profile.display_name} | as of {as_of}\n")
    for a in results.values():
        tail = f" -> {a.provisional_outcome} once approved" if a.provisional_outcome else ""
        print(f"{a.outcome:18s} {a.programme_name}{tail}")
        print(f"{'':18s} {a.summary}")
        if args.detail:
            for r in a.requirements:
                g = f" [OR {r.group_id}]" if r.group_id else ""
                prov = " (provisional)" if r.provisional else ""
                print(f"{'':20s}{ICON[r.status]} {r.requirement_id}{g}{prov}: {r.explanation[:150]}")
                if r.qualitative:
                    for q in r.qualitative.evidence:
                        print(f"{'':24s}evidence: \"{q}\"")
                    for q in r.qualitative.unverified_quotes:
                        print(f"{'':24s}REJECTED quote (not found verbatim, or under 12 characters): \"{q[:80]}\"")
        for act in a.actions[:5]:
            print(f"{'':20s}-> {act.text[:140]}")
        print()
    waiting = checkpoint.pending_review(qual)
    if waiting:
        print(f"{len(waiting)} AI assessment(s) await your review: " + ", ".join(waiting))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
