# GrantPilot

**Which French public funding programmes fit your start-up, checked against official sources, with you in control.**

GrantPilot matches a pre-seed founder's facts to French public funding programmes (JEI, CII, CIR, ACRE, ARCE,
i-Lab, French Tech Tremplin, Prêt d'honneur Initiative France, EIC Accelerator; the Bourse French Tech pages could
not be accessed, so GrantPilot shows them but makes no statement about them). Every rule it
applies is backed by a **verbatim quote from an official source**, checked word for word against a stored, hashed
snapshot of that source. An optional AI step assesses qualitative criteria from the founder's own project
description, and **every AI verdict stays provisional until the founder approves or overrides it**. Nothing is
exported until the founder confirms the results.

![Architecture](docs/architecture.png)

## Live demo

**https://fahadfaisal24.github.io/GrantPilot/** (static version: no account, no key, nothing to install).

- The whole engine (eligibility rules, evidence checks, human checkpoint, audit trail, exports) runs **in your
  browser**: Python compiled to WebAssembly with [Pyodide](https://pyodide.org). There is no server.
- Your cases stay on your device, in the browser's storage.
- The first visit downloads about 15 MB and takes 20–40 seconds to start. Later visits are faster.
- **AI in the static version:** a static site cannot keep an API key secret, so it calls no AI.
  - The fictional demo replays the AI answers recorded with `openai/gpt-oss-120b` (Groq Free plan), and you still
    approve or override each one.
  - For your own description, the qualitative criteria stay "to assess", and you can decide them yourself.
  - For live AI, including the French draft, run GrantPilot locally (below) with a free Groq key.

## What makes it trustworthy

| Principle | How it is enforced |
|---|---|
| No invented rules | Each rule carries a French quote that must appear verbatim in the stored source snapshot; the catalogue build refuses to run otherwise. |
| Unknown is never "met" | The deterministic engine returns MISSING_INFO for any absent fact; outcomes are *preliminary match*, never "eligible". |
| AI cannot add evidence | AI evidence quotes must be found verbatim in the founder's description, or they are discarded and the verdict becomes "insufficient evidence". |
| Human checkpoint | Founder approves or overrides each AI verdict (a reason is required to override), then confirms; any later change re-opens the case. |
| Works without AI | `LLM_PROVIDER=none` keeps the engine, ranking, brief, calendar and dossier fully functional. |
| Auditable | Append-only, hash-chained audit log; confirmed results are frozen in a SHA-256 snapshot. |
| Private by default | Only the project description goes to the AI provider; founder personal data is never sent and is left out of exports unless the founder opts in. |

## Quick start (local)

Requirements: **Python 3.12**, **Node.js 22+**, Git. No Docker needed for local use.

```bash
git clone <this repository> grantpilot && cd grantpilot

# Backend
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
# Optional: put a free Groq API key in .env (GROQ_API_KEY=...), or set LLM_PROVIDER=none
python -m uvicorn app.main:app --port 8000

# Frontend (second terminal)
cd web
npm ci
npm run dev                   # http://localhost:5173
```

On Windows you can start both at once with `powershell -ExecutionPolicy Bypass -File .\start-dev.ps1`.

**Without any AI key:** set `LLM_PROVIDER=none` in `backend/.env`. Everything works except the two optional AI
steps (qualitative assessment and the draft), which are clearly shown as unavailable.

### Single service (as deployed)

```bash
cd web && npm ci && npm run build && cd ../backend
python -m uvicorn app.main:app --port 8000   # serves the UI at http://localhost:8000
```

## Try the demo (2 minutes)

1. Open the app and click **Open the fictional demo** (Lumora Health Labs, a *fictional* Lyon start-up).
2. **Results:** JEI and ACRE show *Information missing*; EIC Accelerator is *Not eligible* (technology readiness 4 < 6).
3. **Facts & description:** set *R&D expenses / total deductible expenses* to `0.22` and *Founder already obtained
   ACRE for this company* to *Yes*, then save. JEI, ACRE and ARCE become *Preliminary match*.
4. **Review:** click **Send description and assess**. Each AI verdict shows the official criterion, the evidence
   quoted from the description, and Approve / Decide differently.
5. Approve or override every verdict, then **Confirm results**.
6. **Deliverables:** ranking, key dates (.ics), meeting brief, AI draft (review it before approving!) and the
   printable dossier.
7. **Audit trail:** every step, with an integrity check.

### Static build (as deployed on GitHub Pages)

```bash
cd backend && python scripts/build_static_bundle.py   # packs the backend for the browser into web/public/py/
cd ../web && npm ci && VITE_STATIC=1 npm run build    # Windows PowerShell: $env:VITE_STATIC="1"; npm run build
```

`.github/workflows/pages.yml` runs the tests, then this build, and publishes `web/dist` on every push to `main`.

## Configuration (`backend/.env`)

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `groq` | `groq`, `ollama` or `none` |
| `GROQ_API_KEY` | – | Free-plan key from console.groq.com; server-side only |
| `GROQ_MODEL` / `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-120b` / `openai/gpt-oss-20b` | Open-weight models (Apache-2.0) |
| `GROQ_TPM_LIMIT` / `GROQ_RPM_LIMIT` | `8000` / `30` | Client-side limiter matching the Free plan |
| `LLM_CACHE_ENABLED` | `true` | Identical requests are answered from a local cache (0 tokens) |
| `CATALOGUE_REVIEW_ENABLED` | `false` | Allow rule validation from the UI (writes catalogue files); keep `false` on public deployments |
| `PUBLIC_DEMO` / `PUBLIC_DEMO_RETENTION_HOURS` | `false` / `24` | Public-demo banner and automatic deletion of inactive cases |
| `DATABASE_URL` | `sqlite:///./data/grantpilot.db` | Local SQLite (gitignored) |
| `LLM_CACHE_SEED_DEMO` | `true` | Load the recorded AI answers for the fictional demo, so the demo costs 0 tokens |
| `LLM_DAILY_TOKEN_BUDGET` | `0` (off) | App-wide provider tokens per UTC day; the Dockerfile sets `150000` |
| `AI_REQUESTS_PER_CLIENT_PER_HOUR` / `AI_MAX_CONCURRENT_REQUESTS` | `0` / `0` (off) | Limits on the two AI endpoints; the Dockerfile sets `10` / `2` |
| `TRUST_PROXY_HEADERS` | `false` | Identify clients by `X-Forwarded-For` behind a proxy (Render, Hugging Face) |

## Tests

```bash
cd backend && python -m pytest -q      # 131 tests, no network: LLM providers are simulated
cd web && npm run build && npm run lint
```

## Project layout

```
backend/
  app/catalogue/    source ingestion, LLM extraction, typed rule schema, quote verification, rule review
  app/eligibility/  deterministic engine, founder profile, human checkpoint
  app/assessor/     AI qualitative assessor (evidence-checked, provisional)
  app/deliverables/ ranking, key dates + .ics, meeting brief, AI drafter, dossier export
  app/cases/        orchestrator (state, gate, audit), SQLModel tables
  app/llm/          provider layer: Groq, Ollama, none; rate limiter, cache, call log
  catalogue/        sources.json, snapshots/, curation/ specs, programmes/ (built), review_log.jsonl
  demo/             fictional Lumora Health Labs profile
web/                React + Vite + TypeScript UI
docs/               architecture, AI disclosure, time saved, human judgment, responsible AI, demo script, deployment
```

## Documentation

- [AI Disclosure](docs/AI_DISCLOSURE.md): models, providers, plans, calls and tokens per run, AI-assisted building
- [Time-Saved Report](docs/TIME_SAVED.md)
- [Human Judgment](docs/HUMAN_JUDGMENT.md)
- [Responsible AI](docs/RESPONSIBLE_AI.md)
- [Architecture](docs/ARCHITECTURE.md) · [Deployment](docs/DEPLOYMENT.md) · [Demo video script](docs/DEMO_SCRIPT.md)

## Disclaimer

GrantPilot gives preliminary indications based on official sources captured on the dates shown. It is not legal,
tax or financial advice and does not guarantee eligibility or funding. Always check the current official rules.
Official texts are quoted for verification with their source.

## Licence and source texts

Code: [MIT](LICENSE). Source texts are not covered by the MIT licence (see [NOTICE](NOTICE)):

- Service-Public / DILA and entreprises.gouv.fr: reused under the Licence Ouverte / Etalab 2.0.
- European Commission: CC BY 4.0.
- **Initiative France** (all rights reserved) and **La French Tech** (contradictory reuse terms): the repository
  keeps only the hash metadata and the hashes of the verified quotes, plus the short quotes themselves with their
  source. To verify those quotes against the full text, recapture it locally with
  `python scripts/ingest_sources.py`. The texts are gitignored. If a page changed since capture, the rebuild checks every
  quote against the new text and refuses to build if any no longer matches.
