"""Fetch every official source in catalogue/sources.json and snapshot it.

Usage (from backend/):  .venv\\Scripts\\python.exe scripts\\ingest_sources.py [source_id ...]
Writes catalogue/snapshots/* and catalogue/ingest_report.json. No LLM involved.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.catalogue.ingest import (  # noqa: E402
    CATALOGUE_DIR,
    SnapshotResult,
    ingest_local_file,
    ingest_source,
    make_client,
    result_dict,
)

POLITE_DELAY_SECONDS = 2.0
MANUAL_DIR = CATALOGUE_DIR / "manual"  # browser-saved pages for sites that block bots


def manual_file(source_id: str) -> Path | None:
    for ext in (".pdf", ".html", ".htm"):
        p = MANUAL_DIR / f"{source_id}{ext}"
        if p.exists():
            return p
    return None


def main(argv: list[str]) -> int:
    sources = json.loads((CATALOGUE_DIR / "sources.json").read_text(encoding="utf-8"))["sources"]
    if argv:
        sources = [s for s in sources if s["id"] in argv]
    results = []
    with make_client() as client:
        for i, src in enumerate(sources):
            local = manual_file(src["id"])
            if local:
                r = ingest_local_file(src, local)
                r.detail = f"manual capture: {local.name}"
            elif src.get("fetch") == "manual_only":
                # Site blocks automated clients: never send requests, report honestly.
                r = SnapshotResult(source_id=src["id"], url=src["url"], final_url=None, ok=False,
                                   status="manual_required",
                                   detail=f"save a browser copy as catalogue/manual/{src['id']}.html or .pdf")
            else:
                if i:
                    time.sleep(POLITE_DELAY_SECONDS)
                r = ingest_source(src, client)
            results.append(result_dict(r))
            mark = "OK " if r.ok else "ERR"
            print(f"[{mark}] {r.source_id:28s} {r.status:13s} http={r.http_status} "
                  f"chars={r.text_chars:6d} {r.detail or ''}")
    (CATALOGUE_DIR / "ingest_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for r in results if r["ok"])
    print(f"\n{ok}/{len(results)} sources snapshotted.")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
