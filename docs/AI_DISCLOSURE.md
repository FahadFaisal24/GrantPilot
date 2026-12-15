# AI Disclosure

All figures below come from GrantPilot's own metadata-only call log (`backend/data/llm_calls.jsonl`, which records
purpose, model, token counts and latency, never prompt text) for the build period 2026-12-08 → 2026-12-12.
Cache hits are listed separately because they consume no provider tokens.

## 1. AI used inside the product

| | Primary | Fallback | Optional local | No-AI mode |
|---|---|---|---|---|
| Provider | GroqCloud | GroqCloud | Ollama (self-hosted) | – |
| Model | `openai/gpt-oss-120b` | `openai/gpt-oss-20b` | configurable (default `qwen2.5:3b`) | – |
| Weights / licence | open weights, Apache-2.0 | open weights, Apache-2.0 | depends on the model chosen: check its licence | – |
| Plan | **Free plan** (no billing enabled, no paid fallback) | Free plan | free, runs locally | – |
| Limits per model (Free plan) | 30 req/min, 1,000 req/day, 8K tokens/min, 200K tokens/day | same | your hardware | – |

- **Where AI is used:** two optional steps only:
  1. **qualitative assessment**: judges qualitative criteria from the founder's project description, citing quotes from it;
  2. **draft**: a French project presentation.

  The build-time catalogue extraction (section 2) also used the same model.
- **Where AI is not used:** the eligibility engine, the evidence verifier, the ranking, key dates and calendar,
  the meeting brief, the dossier and the audit trail are deterministic code.
- **Fallback behaviour:** on rate limits, timeouts or an unavailable model the request goes to the fallback model;
  if that fails too, the step reports the error and the criteria stay "to assess". `LLM_PROVIDER=none` disables
  AI entirely, and the app keeps working.
- **Ollama:** the provider is implemented and covered by simulated tests, but **no local model was pulled or run
  during this build**. It is not part of the demo.
- **Data sent:**
  - Assessor: the project description plus the official French text of each criterion.
  - Drafter: the description plus a fixed whitelist of company facts (registration date, headcount, revenue, region,
    legal form, technology readiness, R&D ratio, business plan yes/no).
  - Never sent: founder personal data (age, unemployment benefits, disability, ACRE history).
- **Groq terms** (as checked on 2026-12-09; re-check before submission): Groq's Services Agreement (§4.2) states
  that customer inputs and outputs are not used to train models. Processing takes place in the United States.
- **Settings:** `reasoning_effort=low`, strict JSON-schema output, temperature 0 (assessor) and 0.3 (drafter).

**Static version (GitHub Pages):** makes **no AI calls at all**. It has no key, so it plays back the 5 recorded
demo answers (0 tokens) and reports "AI not available" for any other description. Every AI call counted below
comes from the server version, which is run locally or deployed with Docker.

## 2. Calls and tokens

### Per run (one founder case)

| Step | Calls | Tokens (measured) | Typical latency per call | Notes |
|---|---|---|---|---|
| Deterministic assessment, ranking, brief, dates, dossier | 0 | 0 | 4 ms (engine), 2 ms (brief) | no AI |
| AI qualitative assessment | 5 (one per programme still in play) | 4,934 (first live run) | 0.8–1.3 s | programmes already blocked or unverifiable are not sent |
| AI draft (optional) | 1 | 1,454–1,602 | 1.6–2.0 s | |
| **Total for a full case** | **6** | **≈ 6,500** | | identical re-runs are answered from cache: 0 tokens |

On the Free plan's 200K tokens/day per model, this is roughly 30 uncached full cases per day. The public
deployment caps usage at 150K tokens/day for the whole app (`LLM_DAILY_TOKEN_BUDGET`).

The fictional demo's 5 assessment answers are recorded in `backend/demo/llm_cache_seed.json` and replayed from
the cache, so a judge running the demo assessment uses **0 tokens**. Those answers were produced by
`openai/gpt-oss-120b` during development and are counted in the table below. The draft is not pre-recorded
(≈ 1.5K tokens), because it depends on the facts and dates of each case.

### Whole build period, by purpose (successful provider calls)

| Purpose | Calls | Prompt tokens | Completion tokens | Total | Cache hits |
|---|---|---|---|---|---|
| Catalogue extraction (9 programmes, build time) | 18 | 50,204 | 19,706 | 69,910 | 3 |
| Qualitative assessment (development + demo runs) | 6 | 4,314 | 1,557 | 5,871 | 14 |
| Project-presentation drafts | 2 | 1,802 | 1,254 | 3,056 | 0 |
| Provider smoke test | 1 | 397 | 370 | 767 | 1 |
| **Total** | **27** | **56,717** | **22,887** | **79,604** | **18** |

**Failed requests** (no completion returned, so the API reported no usage):
- 4 × `LLM_AUTH_FAILED`: a Groq "access denied" network block while on a mobile hotspot, later classified
  separately as `LLM_ACCESS_DENIED`;
- 3 × `LLM_OUTPUT_INVALID`: the model's JSON failed schema validation; these led to the split-and-retry fix.

**Not counted:** 50 `LLM_NOT_CONFIGURED` entries. An automated test of no-AI mode wrote them to the real log
before the tests were isolated. They cost no tokens.

All calls were made with `openai/gpt-oss-120b`; the fallback model was never needed.

## 3. AI-assisted building (declaration)

GrantPilot was built by a solo developer **with AI assistance**:

| Tool | Provider | Model | Plan | Used for |
|---|---|---|---|---|
| Claude Code (VS Code extension) | Anthropic | Claude Opus 5.5 | Claude Free | code generation, tests, catalogue curation specs, documentation, review of official sources |
| GroqCloud | Groq | gpt-oss-120b | Free | first-pass extraction of rules from official pages (section 2) |

The coding assistant used no secrets: the Groq key lives only in `backend/.env` (gitignored) and was never
printed. Human decisions made during the build are in [HUMAN_JUDGMENT.md](HUMAN_JUDGMENT.md).

**Runtime vs. development.** Everything GrantPilot runs uses free-tier, open-weight models: the Groq Free plan,
Apache-2.0 weights, plus a no-AI mode. No paid API, paid fallback or paid dependency is involved, and judges need
no account or key. Claude (Free plan) was used only as a coding assistant during development. It is not part of
the product, and no Anthropic API is called at runtime.
