"""システム状態と定期の点検（docs/m6_operations.md §6）。"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select

from app.admin.system import check_once
from app.core.db import get_sessionmaker
from app.models import CaseEvent, Notification
from tests.api.conftest import login


async def test_system_status_lists_problems_first(client: AsyncClient) -> None:
    h = await login(client, "mori")
    s = (await client.get("/api/admin/system", headers=h)).json()
    assert [x["key"] for x in s["sections"]] == [
        "services",
        "llm",
        "ingest",
        "mail",
        "locks",
        "demo",
    ]
    # 背景案件の見積回収中は回答期限を過ぎている
    late = [p for p in s["problems"] if p["label"] == "回答期限を過ぎた見積依頼"]
    assert late and all(p["case_no"] == late[0]["case_no"] for p in late)
    llm = next(x for x in s["sections"] if x["key"] == "llm")
    assert llm["meter"][1] > 0
    assert (
        await client.get("/api/admin/system", headers=await login(client, "mizuno"))
    ).status_code == 403


async def test_periodic_check_notifies_overdue_once() -> None:
    async with get_sessionmaker()() as db:
        first = await check_once(db)
        await db.commit()
        second = await check_once(db)
        await db.commit()
        assert first["overdue"] == 2 and second["overdue"] == 0
        evs = (await db.scalars(select(CaseEvent).where(CaseEvent.type == "rfq.overdue"))).all()
        assert len(evs) == 2
        notes = (
            await db.scalars(
                select(Notification).where(Notification.event_id.in_([e.id for e in evs]))
            )
        ).all()
        assert len(notes) == 2 and all("見積の回答がありません" in n.text for n in notes)
