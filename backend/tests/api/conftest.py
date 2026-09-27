from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient

from app.core.db import get_sessionmaker
from app.domain.loader import load_world
from app.main import app
from app.seed.run import reset, seed

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session", autouse=True)
async def database() -> None:
    """マイグレーションを当ててから（＝マイグレーション自体の検査も兼ねる）シードする。"""
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    await asyncio.to_thread(command.upgrade, cfg, "head")
    async with get_sessionmaker()() as s:
        await reset(s)
        await s.commit()
        await seed(s, load_world())


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def login(client: AsyncClient, who: str) -> dict[str, str]:
    r = await client.post("/api/auth/login", json={"login": who, "password": "test-pass"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
