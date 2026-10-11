"""マスタの編集（docs/m6_operations.md §7）：影響の事前表示・記録・決裁済みは変わらない。"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import Case, CaseEvent, Notification, User
from tests.api.conftest import login

SUSPEND = {"kind": "supplier", "key": "SUP-101", "changes": {"status": "suspended"}}


async def test_preview_shows_impact_without_changing_anything(client: AsyncClient) -> None:
    h = await login(client, "mori")
    p = (await client.post("/api/admin/masters/preview", json=SUSPEND, headers=h)).json()
    assert [d["text"] for d in p["diffs"]] == ["取引状態：取引中 → 停止"]
    by_case = {i["case_no"]: i["lines"] for i in p["impacts"]}
    assert "アオバ情報システム株式会社の取引先：合格 → 不適合" in by_case["REQ-2026-0512"]
    assert any(
        line.startswith("推薦：アオバ情報システム株式会社") for line in by_case["REQ-2026-0512"]
    )
    assert "REQ-2026-0533" not in by_case  # 決裁済みは影響を受けない
    s = (await client.get("/api/suppliers/SUP-101", headers=h)).json()
    assert s["status"] == "active"  # 事前表示ではデータは変わらない
    assert (
        await client.post(
            "/api/admin/masters/preview", json=SUSPEND, headers=await login(client, "mizuno")
        )
    ).status_code == 403


async def test_apply_records_notifies_and_keeps_approved_cases(client: AsyncClient) -> None:
    h = await login(client, "mori")
    async with get_sessionmaker()() as db:
        approved = (
            await db.scalars(
                select(Case).where(Case.status == "approved", Case.is_demo_fixture.is_(False))
            )
        ).all()
    snaps = {
        c.case_no: (await client.get(f"/api/cases/{c.case_no}/evaluation", headers=h)).json()
        for c in approved
    }

    r = await client.post(
        "/api/admin/masters/apply", json={**SUSPEND, "reason": "品質問題で取引を停止"}, headers=h
    )
    assert r.status_code == 200, r.text
    assert (await client.get("/api/suppliers/SUP-101", headers=h)).json()["status"] == "suspended"
    hist = (
        await client.get("/api/admin/masters/history", params={"key": "SUP-101"}, headers=h)
    ).json()
    assert hist[0]["reason"] == "品質問題で取引を停止" and "REQ-2026-0512" in hist[0]["affected"]
    async with get_sessionmaker()() as db:
        case = await db.scalar(select(Case).where(Case.case_no == "REQ-2026-0512"))
        mizuno = await db.scalar(select(User).where(User.login == "mizuno"))
        assert case and mizuno
        ev = await db.scalar(
            select(CaseEvent).where(
                CaseEvent.case_id == case.id, CaseEvent.type == "master.changed"
            )
        )
        assert ev is not None
        n = await db.scalar(
            select(Notification).where(
                Notification.event_id == ev.id, Notification.user_id == mizuno.id
            )
        )
        assert n is not None and n.text.startswith("マスタの変更で判定が変わりました")
    # 決裁済みは、決裁した時点の判定のまま
    for no, before in snaps.items():
        assert (await client.get(f"/api/cases/{no}/evaluation", headers=h)).json() == before, no

    r = await client.post("/api/admin/masters/apply",
                          json={"kind": "supplier", "key": "SUP-101", "changes": {"status": "active"}, "reason": "戻す"},
                          headers=h)  # fmt: skip
    assert r.status_code == 200


async def test_validation_and_budget_has_no_judgment_impact(client: AsyncClient) -> None:
    h = await login(client, "mori")
    bad = await client.post("/api/admin/masters/preview",
                            json={"kind": "supplier", "key": "SUP-102", "changes": {"contact_email": "x@gmail.com"}},
                            headers=h)  # fmt: skip
    assert bad.status_code == 422 and "example.jp" in bad.json()["detail"]
    b = (await client.post("/api/admin/masters/preview",
                           json={"kind": "budget", "key": "保護具費", "changes": {"annual_amount": 9_000_000}},
                           headers=h)).json()  # fmt: skip
    assert b["impacts"] == [] and b["diffs"][0]["field"] == "annual_amount"
    none = await client.post("/api/admin/masters/apply",
                             json={"kind": "product", "key": "P-4001", "changes": {"standard_unit_price": 760}, "reason": "x"},
                             headers=h)  # fmt: skip
    assert none.status_code == 422  # 変わる項目がない
