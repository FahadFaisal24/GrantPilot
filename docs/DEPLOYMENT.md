# Deployment

## Live: GitHub Pages (static, free, no card, no secret)

**https://fahadfaisal24.github.io/GrantPilot/**

GrantPilot's Python backend also runs **in the browser** with Pyodide (CPython compiled to WebAssembly):
- `backend/app/static_api.py` answers the same API paths as the FastAPI server, with the same request
  validation and the same payloads. A test checks this against the server.
- The UI sends its requests to a Web Worker instead of to `/api`.
- Cases are stored in a SQLite file kept in the browser's IndexedDB, so nothing is sent to a server.
- Pyodide and its packages are loaded from the jsDelivr CDN (pinned to 314.0.8). The GrantPilot code
  (`grantpilot.zip`, about 100 KB) and the `sqlmodel` wheel are served by GitHub Pages.

**AI:** the static site holds no API key, so it calls no AI provider (`app/llm/replay.py`).
- The fictional demo's 5 qualitative verdicts are replayed from `backend/demo/llm_cache_seed.json`. They are
  still provisional until the visitor approves or overrides them.
- Other descriptions get "AI not available here", and the criteria stay "to assess".
- The AI draft needs the server version.

**How it deploys:** `.github/workflows/pages.yml` runs on every push to `main`:
1. backend tests;
2. `scripts/build_static_bundle.py`;
3. `VITE_STATIC=1 npm run build`;
4. publishes `web/dist`.

One-time setup: in the GitHub repository, go to **Settings → Pages → Build and deployment → Source** and select
**GitHub Actions**.

**Tested locally:** in headless Edge, served under `/GrantPilot/`, the full demo walkthrough works:
- the engine starts in about 15 s;
- the AI assessment uses 0 calls and 0 tokens, with 5 recorded answers;
- review, confirmation and deliverables work;
- the case is still there after a reload;
- there are no console errors.

## Server version (live AI): Docker

The server version runs as **one container**: FastAPI serves the API and the built React UI. The `Dockerfile` sets
`PUBLIC_DEMO=true` (banner, cases deleted after 24 h), `CATALOGUE_REVIEW_ENABLED=false` and the abuse protections
below. No secret is baked into the image, and neither are the two source texts that may not be redistributed.
The Dockerfile has not been built yet, because Docker is not installed on the development machine.

Render and Hugging Face may ask for a card or a paid plan for Docker services. The static version above needs
neither.

### Option A: Render (free web service)

1. Push the repository to GitHub. Check first that `backend/.env` and `backend/data/` are not committed; both are
   gitignored.
2. On render.com: **New → Blueprint**, select the repository. `render.yaml` defines a free Docker web service with
   a health check on `/api/health`.
3. When asked for `GROQ_API_KEY`, paste a **Free-plan** Groq key. It is stored as a Render secret, not in the repo.
   To deploy with no AI at all, set `LLM_PROVIDER=none` instead.
4. Open the URL, then check `/api/health` and `/api/llm/status`. The status endpoint reports whether a provider is
   configured; it never shows the key.

Free-plan notes (check Render's current free-tier terms before relying on them):
- the instance sleeps when idle, so the first request after a pause can take about a minute;
- the disk is ephemeral, so cases, the LLM cache and the call log are lost on every restart, including after
  sleeping;
- what is done about it:
  - the fictional demo's AI answers ship in `backend/demo/llm_cache_seed.json`, so the demo assessment costs
    0 tokens and is instant on a fresh instance;
  - the UI explains a vanished case instead of showing a bare error;
  - the banner warns that cases are deleted on restart.

### Option B: Hugging Face Spaces (Docker)

1. Create a Space with the **Docker** SDK, then push this repository to it.
2. In *Settings → Variables and secrets*, add the secret `GROQ_API_KEY` and the variable `PORT=7860` (the port
   Spaces expects).
3. Add to the top of `README.md` the Space metadata block (`sdk: docker`, `app_port: 7860`).

## Budget safety and abuse protection

- **Use a separate Groq key for the deployment**, from an account on the **Free plan with no payment method**, so
  no usage can be charged. This is the only guarantee against cost, and it is an account setting the code cannot
  check. Revoke the key after judging.
- Protections set in the Dockerfile and `render.yaml`. All of them are off for local use:

  | Variable | Value | Effect |
  |---|---|---|
  | `LLM_DAILY_TOKEN_BUDGET` | `150000` | App-wide provider tokens per UTC day, kept below the Free plan's 200K/day. Cache hits cost nothing. When reached, AI steps return *daily AI budget used up* and everything else keeps working. Counted from the call log, so on an ephemeral disk it restarts at 0 after a restart; Groq's own daily limit still applies. |
  | `AI_REQUESTS_PER_CLIENT_PER_HOUR` | `10` | Per-client limit on the AI assessment and draft endpoints (HTTP 429). |
  | `AI_MAX_CONCURRENT_REQUESTS` | `2` | Extra AI requests are refused at once instead of queueing, so slow calls cannot tie up the server. |
  | `TRUST_PROXY_HEADERS` | `true` | Clients are told apart by `X-Forwarded-For` behind Render's proxy. A client can spoof this header, so the per-client limit is a courtesy layer; the daily budget is the hard cap. |
  | `LLM_MAX_RATE_LIMIT_WAIT_SECONDS` | `10` | Fail fast on Groq rate limits instead of holding a request for up to 65 s. |

- `/api/llm/status` shows the budget used and remaining today. It never shows the key.

## Judge instructions (for Devpost)

> Open https://fahadfaisal24.github.io/GrantPilot/ (the first load takes 20–40 seconds while the engine starts in
> your browser), then click **Open the fictional demo** and follow "Try the demo" in the README. No account or key
> is needed, and nothing you enter leaves your browser. The demo's AI step replays recorded answers. To see live AI,
> run GrantPilot locally with a free Groq key (README, "Quick start").
