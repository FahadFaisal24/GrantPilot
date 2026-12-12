# Architecture

![Architecture](architecture.png) (source: [architecture.svg](architecture.svg))

```mermaid
flowchart LR
  subgraph Build["Build time (offline)"]
    S[Official sources<br/>robots.txt respected] --> SN[Hashed snapshots]
    SN --> X[LLM first-pass extraction]
    X --> C[Human curation specs]
    C --> B[build_catalogue: verbatim quote check]
    B --> P[(Programme catalogue<br/>11 programmes · 59 rules)]
  end
  subgraph Run["Run time (FastAPI)"]
    F[Founder facts + description] --> E[Deterministic engine]
    P --> E
    E -->|qualitative criteria| A[AI assessor<br/>Groq gpt-oss · optional]
    A --> V[Evidence verifier<br/>quotes must be in description]
    V --> H{Human checkpoint<br/>approve / override + reason}
    E --> H
    H --> CF[Confirm: SHA-256 snapshot]
    CF --> D[Deliverables: ranking · key dates .ics · brief · AI draft · dossier]
    D --> H2{Founder approves draft}
  end
  E & H & CF & D --> AU[(Hash-chained audit log)]
```

## Components

| Layer | Module | Role |
|---|---|---|
| Sources | `catalogue/sources.json`, `scripts/ingest_sources.py` | Capture official pages into hashed snapshots, respecting robots.txt |
| Catalogue | `app/catalogue/`, `catalogue/curation/`, `scripts/build_catalogue.py` | Typed rules (conditions, OR-groups, AI-assessed, expert review), each with a verified French quote; review status per rule |
| Engine | `app/eligibility/engine.py` | Pure function from profile + catalogue to per-rule status and programme outcome; no I/O, no AI |
| Assessor | `app/assessor/qualitative.py` | One call per programme still in play; strict JSON; quotes verified; results provisional |
| Checkpoint | `app/eligibility/checkpoint.py` | Approve / override (reason required) / reset |
| Orchestrator | `app/cases/orchestrator.py` | Case state (*awaiting review → ready to confirm → confirmed*), the 409 gate for deliverables, audit events |
| Deliverables | `app/deliverables/` | Ranking (not by amount), key dates and RFC 5545 calendar, meeting brief, AI drafter with checks, Markdown/HTML dossier |
| LLM layer | `app/llm/` | Groq / Ollama / none providers, fallback model, rate limiter matching the Free plan, SQLite cache, metadata-only call log |
| API | `app/api/routes.py`, `app/factory.py` | REST under `/api`; also serves the built UI in single-service mode |
| UI | `web/` | React 19 + Vite + TypeScript; hash routes; no secrets |
| Storage | SQLite via SQLModel | Cases, audit events, drafts |

## Key design decisions

- **Deterministic core, AI at the edges.** Eligibility logic is code over typed rules, so it is reproducible and
  testable, and it works with `LLM_PROVIDER=none`.
- **Unknown never means met.** Missing facts give *information missing*. Expert-only criteria never resolve
  automatically.
- **State is derived, not stored.** The case state is computed from the data, so it cannot drift. Confirmation
  freezes a snapshot that includes a catalogue fingerprint, and the UI warns if the catalogue changed afterwards.
- **Secrets stay server-side.** The browser talks only to the backend, and only the backend holds the key.
