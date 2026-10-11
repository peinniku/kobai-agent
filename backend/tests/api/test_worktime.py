"""作業時間の実測（docs/m7_evaluation.md §5）：秒数を工程ごとに足し、案件ごとに集計する。"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import delete

from app.core.db import get_sessionmaker
from app.models import WorkTime
from tests.api.conftest import login


async def test_seconds_add_up_per_phase_and_are_summarised(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    for _ in range(2):
        r = await client.post("/api/work-time", headers=h, json={"items": [
            {"case_no": "REQ-2026-0525", "phase": "compare", "seconds": 90},
            {"case_no": "REQ-2026-0525", "phase": "write", "seconds": 30},
        ]})  # fmt: skip
        assert r.status_code == 204
    bad = await client.post("/api/work-time", headers=h,
                            json={"items": [{"case_no": "REQ-2026-0525", "phase": "compare", "seconds": 999}]})  # fmt: skip
    assert bad.status_code == 422  # 1 回に送れるのは 120 秒まで

    admin = await login(client, "mori")
    s = (await client.get("/api/admin/work-time", headers=admin)).json()
    row = next(c for c in s["cases"] if c["case_no"] == "REQ-2026-0525")
    assert (
        row["minutes"]["compare"] == 3.0 and row["minutes"]["write"] == 1.0 and row["total"] == 4.0
    )
    assert s["as_is"] == {"rfq": 23, "read": 12, "compare": 25, "write": 20}
    assert (await client.get("/api/admin/work-time", headers=h)).status_code == 403
    async with get_sessionmaker()() as db:
        await db.execute(delete(WorkTime))
        await db.commit()
