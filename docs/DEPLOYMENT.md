# Deployment (free, for judges)

The app runs as **one container**: FastAPI serves the API and the built React UI. The `Dockerfile` sets
`PUBLIC_DEMO=true` (banner, cases auto-deleted after 24 h), `CATALOGUE_REVIEW_ENABLED=false`, and the abuse
protections below. **No secret is baked into the image**, and neither are the two source texts that may not be
redistributed (see `.dockerignore`).

> The Dockerfile has not yet been built locally because Docker is not installed on the development machine. The
> first cloud build is its first test. The single-service mode it uses (`uvicorn app.main:app` serving `web/dist`)
> was tested locally.

## Option A: Render (free web service)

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

## Option B: Hugging Face Spaces (Docker)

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

> Open <URL>, click **Open the fictional demo**, and follow the 7 steps in the README's "Try the demo". No account
> or key is needed. Please do not enter real personal data: this is a public demo. Cases are deleted after 24 h of
> inactivity and whenever the free server restarts (it sleeps after a period without visits, so the first load
> can take about a minute).
