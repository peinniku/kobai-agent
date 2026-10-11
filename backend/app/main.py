from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.core.config import get_settings
from app.modules.admin.router import router as admin_router
from app.modules.application.router import router as application_router
from app.modules.auth.router import router as auth_router
from app.modules.cases.evaluation import router as evaluation_router
from app.modules.cases.router import router as cases_router
from app.modules.home.router import router as home_router
from app.modules.ingest.router import router as ingest_router
from app.modules.mail.router import router as mail_router
from app.modules.masters.router import router as masters_router
from app.modules.notify.router import router as notify_router
from app.modules.system.router import router as system_router
from app.modules.worktime.router import router as worktime_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # 出来事を画面へ届ける LISTEN（テストでは張らない。配信は dispatch を直接呼んで確かめる）
    from app.admin import system
    from app.notify.broker import broker

    if get_settings().env != "test":
        broker.start()
        system.start()  # 定期の点検（回答期限切れ・読み取りの詰まり・LLM の上限額）
    yield
    await system.stop()
    await broker.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        lifespan=lifespan,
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
        notify_router,
        home_router,
        worktime_router,
        admin_router,
        system_router,
    ):
        app.include_router(r)
    return app


app = create_app()
