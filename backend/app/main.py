from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.core.config import get_settings
from app.modules.admin.router import router as admin_router
from app.modules.application.router import router as application_router
from app.modules.auth.router import router as auth_router
from app.modules.cases.evaluation import router as evaluation_router
from app.modules.cases.router import router as cases_router
from app.modules.ingest.router import router as ingest_router
from app.modules.mail.router import router as mail_router
from app.modules.masters.router import router as masters_router
from app.modules.system.router import router as system_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="購買稟議アシスタント API",
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    for r in (
        auth_router,
        masters_router,
        cases_router,
        evaluation_router,
        ingest_router,
        application_router,
        mail_router,
        admin_router,
        system_router,
    ):
        app.include_router(r)
    return app


app = create_app()
