# GrantPilot: single container serving the API and the built React UI.
# Secrets are NOT baked in: pass GROQ_API_KEY as a runtime secret (or LLM_PROVIDER=none).

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 \
    PUBLIC_DEMO=true CATALOGUE_REVIEW_ENABLED=false LLM_PROVIDER=groq PORT=8000 \
    LLM_DAILY_TOKEN_BUDGET=150000 AI_REQUESTS_PER_CLIENT_PER_HOUR=10 AI_MAX_CONCURRENT_REQUESTS=2 \
    TRUST_PROXY_HEADERS=true LLM_MAX_RATE_LIMIT_WAIT_SECONDS=10
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=web /web/dist web/dist
RUN useradd --create-home app && mkdir -p backend/data && chown -R app backend/data
USER app
WORKDIR /app/backend
EXPOSE 8000
# exec: uvicorn replaces the shell as PID 1 and receives the stop signal (graceful shutdown).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
