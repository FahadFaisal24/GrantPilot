"""Application factory (importing it has no side effects; app.main builds the real app)."""
from __future__ import annotations

from typing import Iterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlmodel import Session

from .api.guard import AIGuard
from .api.routes import build_router
from .cases.orchestrator import CaseError
from .catalogue.schemas import Programme
from .catalogue.store import load_programmes
from .config import BACKEND_DIR, Settings, get_settings
from .db import init_db, make_engine
from .llm import build_service
from .llm.service import LLMService


def create_app(settings: Settings | None = None, *, llm: LLMService | None = None, engine=None,
               programmes: list[Programme] | None = None, reload_programmes=None,
               set_rule_status=None) -> FastAPI:
    settings = settings or get_settings()
    llm = llm or build_service(settings)
    engine = engine or make_engine(settings.database_url)
    init_db(engine)
    programmes = programmes if programmes is not None else load_programmes()

    def get_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app = FastAPI(title="GrantPilot API", version="0.2.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(CaseError)
    def case_error(_: Request, exc: CaseError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content={"error": type(exc).__name__, "detail": str(exc)})

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "programmes": len(programmes)}

    @app.get("/api/llm/status")
    def llm_status() -> dict:
        """Provider configuration only. Never includes the API key."""
        return {**llm.provider.status(), **llm.budget_status()}

    from .catalogue.review import set_status
    app.include_router(build_router(
        get_session, programmes, llm,
        catalogue_review_enabled=settings.catalogue_review_enabled,
        reload_programmes=reload_programmes or load_programmes,
        set_rule_status=set_rule_status or set_status,
        public_demo=settings.public_demo, retention_hours=settings.public_demo_retention_hours,
        ai_guard=AIGuard(settings.ai_requests_per_client_per_hour, settings.ai_max_concurrent_requests,
                         settings.trust_proxy_headers)))

    web_dist = BACKEND_DIR.parent / "web" / "dist"
    if settings.serve_web and (web_dist / "index.html").exists():
        # Single-service deployment: the UI is served by FastAPI after the /api routes.
        import mimetypes

        from fastapi.staticfiles import StaticFiles
        # Windows can map .js to text/plain via the registry; browsers then refuse module scripts.
        mimetypes.add_type("text/javascript", ".js")
        mimetypes.add_type("text/css", ".css")
        mimetypes.add_type("image/svg+xml", ".svg")
        app.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return app
