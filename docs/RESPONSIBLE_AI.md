# Responsible AI

## 1. Intended use and limits

- **For:** French pre-seed founders who want a first, sourced overview of public funding programmes before
  talking to an adviser.
- **Not:** legal, tax or financial advice. It does not guarantee eligibility or funding. Outcomes are worded
  *preliminary match*, *information missing*, *needs assessment* or *not eligible*, never "eligible".
- **Coverage:** 11 programmes, with rules as captured on the dates shown. Official rules change, and a stale
  source is shown with its capture date.
- **Language:** the interface is in English; official quotes and the draft are in French. Founders who do not
  read either language are not well served yet.

## 2. Controlling errors and hallucinations

| Risk | Control |
|---|---|
| Invented rules | Every rule quotes its official source verbatim. The quote is checked against a hashed snapshot, and the catalogue build fails if it does not match. |
| Missing facts read as "met" | The deterministic engine returns *information missing*. |
| Invented evidence | AI quotes must appear verbatim (after normalisation, at least 12 characters) in the founder's description, otherwise they are discarded and the verdict becomes *insufficient evidence*. |
| Overconfident AI | All AI verdicts are provisional until the founder approves or overrides them. The AI cannot decide expert-only criteria. |
| Invalid output | Strict JSON-schema output. Invalid responses are rejected, not repaired by guessing. |
| Draft errors | Automatic checks for numbers not in the facts, eligibility claims and unknown facts. The founder must approve the draft. |
| Silent changes | Confirmed results are frozen (SHA-256, including a catalogue fingerprint). Later edits re-open the case, and the audit log is hash-chained. |
| Dependence on AI | `LLM_PROVIDER=none` keeps the core working. The AI is used only in two optional steps. |

## 3. Prompt injection

The founder's description is sent to the model and could contain instructions. Mitigations:

- it is placed inside `<project_description>` tags, and the system prompt tells the model it is data, not
  instructions;
- the model can only return a fixed JSON schema;
- any quote it returns must exist in the description;
- every verdict still needs human review.

A founder could still talk the model into a favourable *provisional* verdict about their own description. That
only affects their own case, and the official rules and deterministic checks cannot be changed this way.
Source pages are not given to the model at runtime: only curated, verified rule text is.

## 4. Privacy

- **Data minimisation:**
  - Sent to the AI provider: the project description and the criterion text (assessor); the description and a
    whitelist of company facts (drafter).
  - Never sent: founder personal data (age, unemployment benefits, disability, ACRE history).
- **Provider:** Groq, United States. Groq's terms state that inputs are not used for training. Founders are told
  before the description is sent ("Send description and assess").
- **Static version (GitHub Pages):** everything runs in the visitor's browser and cases are stored in its own
  storage (IndexedDB). Nothing is sent to GrantPilot or to an AI provider. The browser downloads Pyodide from the
  jsDelivr CDN, which sees an ordinary file request.
- **Storage (server version):** local SQLite. A case can be deleted with its audit trail and drafts. In public-demo mode, cases are
  deleted automatically after 24 h of inactivity, and a banner asks users not to enter real personal data.
- **Exports:** personal data is left out unless the founder opts in.
- **Logs:** the LLM call log holds metadata only (purpose, model, tokens, latency), never prompt or response text.
- **Demo data:** the demo company *Lumora Health Labs* and its founder are fictional.

## 5. Security

- The Groq key exists only as a server environment variable. It is never sent to the browser, never logged and
  never committed. A test checks that it does not appear in API responses.
- On public deployments, catalogue editing is disabled (`CATALOGUE_REVIEW_ENABLED=false`).
- HTML exports are escaped by the template engine (Jinja2 autoescape).

## 6. Sources and reuse

- Sources were captured only where `robots.txt` allows it. When Bpifrance returned HTTP 403 we did not try to get
  around it: those sources are *manual only* and shown as *Source not verified*.
- The French Tech Tremplin PDF could only be partly extracted. Rules from unreadable parts were not created.
- Some pages, such as the CIR page, carry older "last updated" dates, and the UI shows capture dates.
- **Reuse:** the code is MIT-licensed; source texts are not.
  - Service-Public / DILA and entreprises.gouv.fr content is reused under the Licence Ouverte / Etalab 2.0.
  - European Commission content is reused under CC BY 4.0. These reuse terms were checked against each site's legal
    notice on 2026-12-13.
  - Initiative France's legal notice reserves all rights, and La French Tech's legal notice contradicts itself. For
    these two, the repository and the Docker image contain only the hash metadata, the hashes of the verified quotes
    and the short quotes themselves (with source). The full texts can be recaptured locally with
    `scripts/ingest_sources.py`.

## 7. Fairness

- Rules are applied identically to every founder. Ranking does not use funding amount or any personal
  characteristic.
- Criteria that concern founder characteristics (age, QPV residence, disability, unemployment) come from the
  official rules. They are treated as personal data and are optional to enter.
- Missing information never counts against a founder silently: it is listed as a question to answer.

## 8. Public demo abuse protection

- An app-wide daily token budget (150K, below the Free plan's 200K/day) stops AI steps before the shared quota is
  used up.
- A per-client hourly limit and a concurrency cap protect the AI endpoints.
- Cases are only reachable by their random ID; there is no endpoint that lists cases.
- See [DEPLOYMENT.md](DEPLOYMENT.md).

## 9. Environmental footprint

- 0 AI calls for the core path. About 6 calls (≈ 6.5K tokens) for a full case with the optional AI steps.
- Identical requests are served from a local cache at 0 tokens. The fictional demo's AI answers are recorded once
  and replayed on every new server, so judges' demo runs cost no inference.
- Programmes that are already excluded or unverifiable are not sent to the model.
- Open-weight models on shared inference; `reasoning_effort=low`.
