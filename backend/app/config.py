"""Backend settings, loaded from environment variables / backend/.env.

Secrets (GROQ_API_KEY) live only here, on the server side. They are excluded
from repr() and never returned by any API endpoint.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # the in-browser build has no .env and does not ship python-dotenv
    def load_dotenv(*_args, **_kwargs) -> bool:
        return False

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"

load_dotenv(BACKEND_DIR / ".env", override=False)


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "")
    return int(raw) if raw.strip() else default


@dataclass(frozen=True)
class Settings:
    llm_provider: str = "groq"

    groq_api_key: str | None = field(default=None, repr=False)
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str | None = "openai/gpt-oss-20b"
    groq_reasoning_effort: str = "low"
    groq_tpm_limit: int = 8000
    groq_rpm_limit: int = 30

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"

    llm_timeout_seconds: int = 60
    llm_max_input_tokens: int = 5500
    llm_max_rate_limit_wait_seconds: int = 65
    llm_cache_enabled: bool = True
    llm_cache_path: Path = DATA_DIR / "llm_cache.sqlite"
    llm_call_log_path: Path = DATA_DIR / "llm_calls.jsonl"
    # Recorded AI answers for the fictional demo, loaded into the cache at start-up (None = off).
    llm_cache_seed_path: Path | None = None

    database_url: str = f"sqlite:///{(DATA_DIR / 'grantpilot.db').as_posix()}"
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)
    # Lets the UI change catalogue rule review status (writes catalogue files).
    # Keep false on any public deployment.
    catalogue_review_enabled: bool = False
    # Public demo (e.g. judges): shows a 'no real personal data' banner and deletes
    # cases older than public_demo_retention_hours.
    public_demo: bool = False
    public_demo_retention_hours: int = 24
    # Serve the built React app (web/dist) from FastAPI when it exists (single-service deploy).
    serve_web: bool = True
    # Abuse protection for shared deployments (0 = off). The daily budget counts provider tokens
    # (cache hits are free) for the whole app per UTC day and stops AI steps before the Groq Free
    # plan's 200K tokens/day is reached. The other two limit the AI endpoints (assessment, draft).
    llm_daily_token_budget: int = 0
    ai_requests_per_client_per_hour: int = 0
    ai_max_concurrent_requests: int = 0
    # Behind a reverse proxy (Render, Hugging Face): identify clients by X-Forwarded-For.
    trust_proxy_headers: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        fallback = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b").strip()
        return cls(
            llm_provider=os.getenv("LLM_PROVIDER", "groq").strip().lower(),
            groq_api_key=(os.getenv("GROQ_API_KEY") or "").strip() or None,
            groq_base_url=os.getenv("GROQ_BASE_URL", cls.groq_base_url).rstrip("/"),
            groq_model=os.getenv("GROQ_MODEL", cls.groq_model).strip(),
            groq_fallback_model=fallback or None,
            groq_reasoning_effort=os.getenv("GROQ_REASONING_EFFORT", "low").strip(),
            groq_tpm_limit=_int("GROQ_TPM_LIMIT", 8000),
            groq_rpm_limit=_int("GROQ_RPM_LIMIT", 30),
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", cls.ollama_base_url).rstrip("/"),
            ollama_model=os.getenv("OLLAMA_MODEL", cls.ollama_model).strip(),
            llm_timeout_seconds=_int("LLM_TIMEOUT_SECONDS", 60),
            llm_max_input_tokens=_int("LLM_MAX_INPUT_TOKENS", 5500),
            llm_max_rate_limit_wait_seconds=_int("LLM_MAX_RATE_LIMIT_WAIT_SECONDS", 65),
            llm_cache_enabled=_bool(os.getenv("LLM_CACHE_ENABLED"), True),
            llm_cache_seed_path=(BACKEND_DIR / "demo" / "llm_cache_seed.json"
                                 if _bool(os.getenv("LLM_CACHE_SEED_DEMO"), True) else None),
            database_url=os.getenv("DATABASE_URL", cls.database_url),
            catalogue_review_enabled=_bool(os.getenv("CATALOGUE_REVIEW_ENABLED"), False),
            public_demo=_bool(os.getenv("PUBLIC_DEMO"), False),
            public_demo_retention_hours=_int("PUBLIC_DEMO_RETENTION_HOURS", 24),
            serve_web=_bool(os.getenv("SERVE_WEB"), True),
            llm_daily_token_budget=_int("LLM_DAILY_TOKEN_BUDGET", 0),
            ai_requests_per_client_per_hour=_int("AI_REQUESTS_PER_CLIENT_PER_HOUR", 0),
            ai_max_concurrent_requests=_int("AI_MAX_CONCURRENT_REQUESTS", 0),
            trust_proxy_headers=_bool(os.getenv("TRUST_PROXY_HEADERS"), False),
            cors_origins=tuple(
                o.strip()
                for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
                if o.strip()
            ),
        )


def get_settings() -> Settings:
    return Settings.from_env()
