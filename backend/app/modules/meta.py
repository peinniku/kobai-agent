"""シード時に保存した app_meta（デモの平行移動量・年度開始日など）を読む。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppMeta


@dataclass(frozen=True)
class DemoMeta:
    anchor: date
    shift_days: int
    fiscal_year: int
    fiscal_year_start: date
    seeded_at: str | None = None


async def demo_meta(db: AsyncSession) -> DemoMeta:
    row = await db.get(AppMeta, "demo")
    if row is None:
        raise RuntimeError("app_meta.demo がありません。シードを実行してください")
    v = row.value
    return DemoMeta(
        anchor=date.fromisoformat(v["anchor"]),
        shift_days=int(v["shift_days"]),
        fiscal_year=int(v["fiscal_year"]),
        fiscal_year_start=date.fromisoformat(v["fiscal_year_start"]),
        seeded_at=v.get("seeded_at"),
    )
