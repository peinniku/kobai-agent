from __future__ import annotations

import time
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app import __version__
from app.core import clock
from app.core.config import get_settings
from app.modules.auth.deps import Db
from app.modules.meta import demo_meta

router = APIRouter(prefix="/api", tags=["system"])


class HealthOut(BaseModel):
    status: str
    version: str
    env: str
    today: date
    db_ms: float
    demo_anchor: date | None
    demo_shift_days: int | None
    demo_seeded_at: str | None = (
        None  # シードし直すと変わる（仕入先シミュレータが古い記録を消す目印）
    )


@router.get("/health", response_model=HealthOut)
async def health(db: Db) -> HealthOut:
    t0 = time.perf_counter()
    await db.execute(text("select 1"))
    db_ms = round((time.perf_counter() - t0) * 1000, 2)
    try:
        meta = await demo_meta(db)
        anchor, shift, seeded = meta.anchor, meta.shift_days, meta.seeded_at
    except RuntimeError:
        anchor, shift, seeded = None, None, None
    return HealthOut(
        status="ok", version=__version__, env=get_settings().env, today=clock.today(),
        db_ms=db_ms, demo_anchor=anchor, demo_shift_days=shift, demo_seeded_at=seeded,
    )  # fmt: skip
