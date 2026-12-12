"""Extract DRAFT requirements for each programme from stored snapshots.

Usage (from backend/):  .venv\\Scripts\\python.exe scripts\\extract_requirements.py [programme_id ...]
Writes catalogue/drafts/<programme_id>.json (raw LLM drafts, history only).
Never overwrites a programme file that contains human-validated requirements.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.catalogue.extract import extract_programme  # noqa: E402
from app.catalogue.ingest import CATALOGUE_DIR, SNAPSHOT_DIR  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.llm import LLMError, build_service  # noqa: E402

OUT_DIR = CATALOGUE_DIR / "drafts"  # raw LLM drafts; curated catalogue is built by build_catalogue.py


def main(argv: list[str]) -> int:
    sources = json.loads((CATALOGUE_DIR / "sources.json").read_text(encoding="utf-8"))["sources"]
    by_programme: dict[str, list[dict]] = defaultdict(list)
    for s in sources:
        by_programme[s["programme_id"]].append(s)
    targets = argv or list(by_programme)

    service = build_service(get_settings())
    print("LLM:", service.provider.status())
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    failures = 0
    for pid in targets:
        out_path = OUT_DIR / f"{pid}.json"
        if out_path.exists():
            existing = json.loads(out_path.read_text(encoding="utf-8"))
            if any(r.get("review_status") != "draft" for r in existing.get("requirements", [])):
                print(f"[SKIP] {pid}: contains human-reviewed requirements; not overwriting")
                continue
        print(f"[....] {pid}")
        try:
            prog = extract_programme(pid, by_programme[pid], SNAPSHOT_DIR, service)
        except LLMError as exc:
            failures += 1
            print(f"[ERR ] {pid}: {exc.to_dict()}")
            continue
        out_path.write_text(prog.model_dump_json(indent=2) + "\n", encoding="utf-8")
        ex = prog.extraction
        print(f"[OK  ] {pid}: {len(prog.requirements)} verified requirement(s), "
              f"{len(prog.rejected_candidates)} rejected, state={prog.verification_state}, "
              f"calls={ex.get('model_calls')} cached={ex.get('cached_calls')} tokens={ex.get('total_tokens')}"
              f"{' FAILED_CHUNKS=' + str(len(ex['failed_chunks'])) if ex.get('failed_chunks') else ''}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
