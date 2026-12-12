"""Export the recorded AI answers for the FICTIONAL demo into demo/llm_cache_seed.json.

Public deployments run on an ephemeral disk, so their LLM cache starts empty after every restart. The
seed file lets the demo's AI assessment cost 0 tokens on a fresh server.

This script makes NO provider call. It replays the demo flow against the local cache
(data/llm_cache.sqlite) with a provider that refuses every request, and exports only the cache entries
the demo actually hit. Entries are model answers about the fictional Lumora Health Labs description:
no secrets and no real personal data. If an entry is missing, run the demo once locally with the AI
enabled, then run this script again.

Usage (from backend/): .venv\\Scripts\\python.exe scripts\\export_demo_cache.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session  # noqa: E402

from app.cases.orchestrator import Orchestrator  # noqa: E402
from app.catalogue.store import load_programmes  # noqa: E402
from app.config import BACKEND_DIR, DATA_DIR, Settings  # noqa: E402
from app.db import init_db, make_engine  # noqa: E402
from app.llm.base import LLMNotConfigured, LLMProvider, LLMRequest, LLMResponse  # noqa: E402
from app.llm.cache import LLMCache  # noqa: E402
from app.llm.service import LLMService  # noqa: E402

SEED = BACKEND_DIR / "demo" / "llm_cache_seed.json"
# The demo walkthrough in the README: step 3 edits these two facts before the AI assessment.
WALKTHROUGH_EDITS = {"rd_expense_ratio": 0.22, "founder_obtained_acre_for_this_company": True}


class OfflineGroq(LLMProvider):
    """Same cache identity as the deployed Groq provider, but never sends anything."""
    name = "groq"

    def __init__(self, settings: Settings):
        self.models = [m for m in (settings.groq_model, settings.groq_fallback_model) if m]
        self.misses = 0

    @property
    def cache_identity(self) -> str:
        return f"groq:{'|'.join(self.models)}"

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.misses += 1
        raise LLMNotConfigured("offline export: not in the local cache", provider=self.name)

    def status(self):
        return {"provider": self.name, "configured": False}


class RecordingCache(LLMCache):
    def __init__(self, path: Path):
        super().__init__(path)
        self.hits: dict[str, str] = {}

    def get(self, key: str):
        hit = super().get(key)
        if hit is not None:
            self.hits[key] = self.get_raw(key)
        return hit


def main() -> int:
    settings = Settings.from_env()
    provider = OfflineGroq(settings)
    cache = RecordingCache(DATA_DIR / "llm_cache.sqlite")
    llm = LLMService(provider, cache=cache)  # no call log: nothing is spent
    engine = make_engine("sqlite://")
    init_db(engine)
    programmes = load_programmes()
    with Session(engine) as session:
        o = Orchestrator(session, programmes, llm)
        for edits in ({}, WALKTHROUGH_EDITS):  # demo as opened, and after the walkthrough's step 3
            case = o.create_demo_case()
            if edits:
                o.update_profile(case.id, edits, None, None)
            run = o.run_ai(case.id)
            print(f"demo {'with walkthrough edits' if edits else 'as opened'}: "
                  f"{run.cache_hits} cached answers, {provider.misses} missing so far")
    if provider.misses:
        print("Some demo answers are not in the local cache: run the demo once with the AI enabled, then retry.")
    entries = [{"key": k, "response_json": v} for k, v in sorted(cache.hits.items())]
    SEED.write_text(json.dumps({
        "_note": "Recorded AI answers for the fictional demo only (Lumora Health Labs). Loaded into the LLM "
                 "cache at start-up so the demo costs 0 tokens. Regenerate with scripts/export_demo_cache.py.",
        "provider_identity": provider.cache_identity,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entries": entries}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(entries)} entries to {SEED.relative_to(BACKEND_DIR)}")
    return 1 if provider.misses else 0


if __name__ == "__main__":
    raise SystemExit(main())
