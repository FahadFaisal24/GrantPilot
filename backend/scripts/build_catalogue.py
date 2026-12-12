"""Build the catalogue from curation specs (catalogue/curation/<programme>.json).

For every requirement the build:
  - checks the French quote appears VERBATIM in the stored snapshot of its source,
  - validates conditions against the typed FIELD_SPECS vocabulary,
  - checks every group referenced is declared,
and REFUSES to write anything if a single check fails.

Output: catalogue/programmes/<programme>.json with review_status "curated"
(AI-curated, quote-verified, NOT yet human-validated). Human validation is a
separate step (review_catalogue.py set ... validated) and is never implied.

Programmes listed in sources.json without a curation spec are written as
source_unverified stubs with no requirements.

Usage (from backend/): .venv\\Scripts\\python.exe scripts\\build_catalogue.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.catalogue.extract import load_latest_snapshot  # noqa: E402
from app.catalogue.ingest import CATALOGUE_DIR, SNAPSHOT_DIR  # noqa: E402
from app.catalogue.schemas import KeyDate, Programme, Requirement, SourceRef  # noqa: E402
from app.evidence.text import normalise, quote_in_source  # noqa: E402

CURATION_DIR = CATALOGUE_DIR / "curation"
DRAFT_DIR = CATALOGUE_DIR / "drafts"
OUT_DIR = CATALOGUE_DIR / "programmes"
LOG = CATALOGUE_DIR / "review_log.jsonl"
MANIFEST_NAME = "quotes_verified.json"


class BuildError(Exception):
    pass


def quote_hash(quote: str) -> str:
    return hashlib.sha256(normalise(quote).encode("utf-8")).hexdigest()


def load_manifest(source_id: str, text_sha256: str) -> set[str]:
    """Hashes of quotes previously verified against this exact snapshot text (same text_sha256)."""
    path = SNAPSHOT_DIR / source_id / MANIFEST_NAME
    if not path.exists():
        return set()
    m = json.loads(path.read_text(encoding="utf-8"))
    return set(m.get("quote_sha256", [])) if m.get("text_sha256") == text_sha256 else set()


def build_programme(spec: dict, sources: list[dict], manifests: dict[str, dict] | None = None) -> Programme:
    """Build one programme. When a snapshot's text is present, quotes are checked against it and their
    hashes are added to `manifests` (written by main()). When only the hash metadata is present (text not
    redistributable), a quote passes only if it was verified before against the same text_sha256."""
    pid = spec["programme_id"]
    errors: list[str] = []
    snaps: dict[str, tuple[dict, str | None]] = {}
    refs: list[SourceRef] = []
    verified_quotes = spec.get("page_verified_quote", {})
    seen_ok: dict[str, set[str]] = defaultdict(set)

    def verify(sid: str, quote: str) -> bool:
        meta, text = snaps[sid]
        if text is None:
            return quote_hash(quote) in load_manifest(sid, meta["text_sha256"])
        ok = quote_in_source(quote, text)
        if ok:
            seen_ok[sid].add(quote_hash(quote))
        return ok

    for src in sources:
        snap = load_latest_snapshot(SNAPSHOT_DIR, src["id"])
        if snap is None:
            refs.append(SourceRef(source_id=src["id"], url=src["url"], authority=src["authority"],
                                  retrieved_at=None, text_sha256=None, capture=None, available=False,
                                  access_note=src.get("access_note") or "no snapshot available"))
            continue
        snaps[src["id"]] = snap
        vq = verified_quotes.get(src["id"])
        if vq and not verify(src["id"], vq):
            errors.append(f"page_verified_quote for {src['id']} not found in snapshot")
        refs.append(SourceRef(source_id=src["id"], url=src["url"], authority=src["authority"],
                              retrieved_at=snap[0]["retrieved_at"], text_sha256=snap[0]["text_sha256"],
                              capture=snap[0].get("capture", "automated_fetch"), available=True,
                              page_verified_date_quote=vq))

    def check_quote(label: str, quote: str | None, source_id: str | None) -> None:
        if quote is None:
            return
        sid = source_id or spec.get("default_source_id")
        if sid not in snaps:
            errors.append(f"{label}: source '{sid}' has no snapshot")
        elif not verify(sid, quote):
            hint = ("" if snaps[sid][1] is not None else
                    " (snapshot text is not stored in the repository, so only previously verified quotes can"
                    " be checked; recapture it with scripts/ingest_sources.py)")
            errors.append(f"{label}: quote not found verbatim in {sid}: {quote[:80]!r}{hint}")

    for k in ("amount_quote", "availability_quote", "deadline_quote"):
        check_quote(k, spec.get(k), spec.get(f"{k}_source_id"))
    key_dates = []
    for i, kd in enumerate(spec.get("key_dates", [])):
        kd = {**kd, "source_id": kd.get("source_id") or spec.get("default_source_id")}
        check_quote(f"key_dates[{i}]", kd["quote_fr"], kd["source_id"])
        try:
            key_dates.append(KeyDate(**kd))
        except Exception as exc:
            errors.append(f"key_dates[{i}]: {str(exc).splitlines()[-1][:200]}")

    groups = spec.get("groups", {})
    reqs: list[Requirement] = []
    seen_keys: set[str] = set()
    for r in spec["requirements"]:
        key = r["key"]
        if key in seen_keys:
            errors.append(f"duplicate key {key}")
        seen_keys.add(key)
        sid = r.get("source_id") or spec.get("default_source_id")
        check_quote(key, r["quote_fr"], sid)
        g = r.get("group")
        if g and g not in groups:
            errors.append(f"{key}: undeclared group '{g}'")
        try:
            reqs.append(Requirement(
                id=f"{pid}.{key}",
                programme_id=pid,
                description_en=r["description_en"],
                category=r["category"],
                evaluation=r["evaluation"],
                conditions=r.get("conditions", []),
                scheme=spec.get("scheme_scope"),
                group_id=g,
                group_logic=groups[g]["logic"] if g in groups else "all",
                group_label=groups[g]["label"] if g in groups else None,
                depends_on_programme=r.get("depends_on_programme"),
                quote_fr=r["quote_fr"],
                source_id=sid,
                source_text_sha256=snaps[sid][0]["text_sha256"] if sid in snaps else "",
                quote_verified=sid in snaps and verify(sid, r["quote_fr"]),
                review_status="curated",
                curation_rationale=r.get("rationale"),
            ))
        except Exception as exc:  # pydantic validation
            errors.append(f"{key}: {str(exc).splitlines()[-1][:200]}")
    if errors:
        raise BuildError(f"{pid}:\n  - " + "\n  - ".join(errors))
    if manifests is not None:
        for sid, hashes in seen_ok.items():
            manifests[sid] = {"text_sha256": snaps[sid][0]["text_sha256"], "quote_sha256": sorted(hashes)}

    draft_path = DRAFT_DIR / f"{pid}.json"
    extraction = {}
    if draft_path.exists():
        d = json.loads(draft_path.read_text(encoding="utf-8"))
        extraction = {**d.get("extraction", {}),
                      "llm_draft_requirements": len(d.get("requirements", [])),
                      "llm_draft_rejected_quotes": len(d.get("rejected_candidates", [])),
                      "draft_file": f"drafts/{pid}.json"}
    return Programme(
        id=pid,
        name=spec["name"],
        scheme_scope=spec.get("scheme_scope"),
        funding_type=spec["funding_type"],
        summary_en=spec.get("summary_en"),
        benefit_en=spec.get("benefit_en"),
        availability=spec["availability"],
        availability_quote=spec.get("availability_quote"),
        deadline_iso=spec.get("deadline_iso"),
        deadline_quote=spec.get("deadline_quote"),
        amount_quote=spec.get("amount_quote"),
        verification_state="source_verified" if snaps else "source_unverified",
        sources=refs,
        requirements=reqs,
        known_limitations=spec.get("known_limitations", []),
        key_dates=key_dates,
        review_status="curated",
        extraction=extraction,
    )


def stub(pid: str, sources: list[dict]) -> Programme:
    refs = [SourceRef(source_id=s["id"], url=s["url"], authority=s["authority"], retrieved_at=None,
                      text_sha256=None, capture=None, available=False,
                      access_note=s.get("access_note") or "no snapshot available") for s in sources]
    return Programme(
        id=pid, name=pid.replace("_", " ").title(), funding_type=None, summary_en=None,
        availability="unknown", verification_state="source_unverified", sources=refs, requirements=[],
        known_limitations=["Official source could not be retrieved; no eligibility rules are asserted."],
    )


def main() -> int:
    sources = json.loads((CATALOGUE_DIR / "sources.json").read_text(encoding="utf-8"))["sources"]
    by_prog: dict[str, list[dict]] = defaultdict(list)
    for s in sources:
        by_prog[s["programme_id"]].append(s)

    built: dict[str, Programme] = {}
    manifests: dict[str, dict] = {}
    failures: list[str] = []
    for pid, srcs in by_prog.items():
        spec_path = CURATION_DIR / f"{pid}.json"
        if not spec_path.exists():
            built[pid] = stub(pid, srcs)
            continue
        try:
            built[pid] = build_programme(json.loads(spec_path.read_text(encoding="utf-8")), srcs, manifests)
        except BuildError as exc:
            failures.append(str(exc))
    if failures:
        print("BUILD FAILED - nothing written:\n" + "\n".join(failures))
        return 1

    for sid, m in manifests.items():  # only sources whose text was present this run
        (SNAPSHOT_DIR / sid / MANIFEST_NAME).write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now =datetime.now(timezone.utc).isoformat(timespec="seconds")
    with LOG.open("a", encoding="utf-8") as log:
        for pid, prog in built.items():
            out = OUT_DIR / f"{pid}.json"
            if out.exists():  # preserve any human review decisions already made
                old = json.loads(out.read_text(encoding="utf-8"))
                human = {r["id"]: r for r in old.get("requirements", [])
                         if r.get("review_status") in ("validated", "rejected")}
                for r in prog.requirements:
                    if r.id in human and human[r.id].get("quote_fr") == r.quote_fr:
                        r.review_status = human[r.id]["review_status"]
                        r.reviewer_note = human[r.id].get("reviewer_note")
            out.write_text(prog.model_dump_json(indent=2) + "\n", encoding="utf-8")
            log.write(json.dumps({"ts": now, "reviewer": "ai_curation", "action": "build_catalogue",
                                  "programme_id": pid, "requirements": len(prog.requirements),
                                  "verification_state": prog.verification_state}, ensure_ascii=False) + "\n")
            det = sum(r.evaluation == "deterministic" for r in prog.requirements)
            print(f"[OK] {pid:32s} {prog.verification_state:18s} reqs={len(prog.requirements):2d} "
                  f"(deterministic={det}) status={prog.review_status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
