"""監査と状態是正（docs/m6_operations.md §5）。"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import Case, Notification, User
from tests.api.conftest import login

# デモデータの日付は基準日に固定だが、監査の期間は実際の今日から数える。日が経っても落ちないよう全期間で見る
ALL = 3650


async def test_audit_is_admin_only_and_filters(client: AsyncClient) -> None:
    mizuno = await login(client, "mizuno")
    assert (await client.get("/api/admin/audit/events", headers=mizuno)).status_code == 403
    h = await login(client, "mori")
    page = (
        await client.get(
            "/api/admin/audit/events",
            params={"kind": "approval", "limit": 5, "days": ALL},
            headers=h,
        )
    ).json()
    assert len(page["items"]) == 5 and all(e["type"].startswith("approval.") for e in page["items"])
    assert page["next_before"] is not None
    more = (await client.get("/api/admin/audit/events",
                             params={"kind": "approval", "limit": 5, "days": ALL, "before": page["next_before"]}, headers=h)).json()  # fmt: skip
    assert max(e["at"] for e in more["items"]) <= min(e["at"] for e in page["items"])
    assert not {e["id"] for e in more["items"]} & {e["id"] for e in page["items"]}
    ats = [e["at"] for e in page["items"]]
    assert ats == sorted(ats, reverse=True)  # 日時の新しい順
    one = (
        await client.get(
            "/api/admin/audit/events", params={"case_no": "REQ-2026-0525", "days": ALL}, headers=h
        )
    ).json()
    assert {e["case_no"] for e in one["items"]} == {"REQ-2026-0525"}
    llm = (await client.get("/api/admin/audit/llm", headers=h)).json()
    assert llm["calls"] == len(llm["items"])


async def test_correction_needs_reason_is_recorded_and_notifies(client: AsyncClient) -> None:
    h = await login(client, "mori")
    opts = (await client.get("/api/admin/cases/REQ-2026-0525/corrections", headers=h)).json()
    assert [o["action"] for o in opts] == ["reassign"]  # 比較中・占有なし・依頼なし：担当替えだけ
    assert opts[0]["target"] == "mizuno" and opts[0]["label"] == "担当を水野 遥に替える"
    r = await client.post("/api/admin/cases/REQ-2026-0525/corrections",
                          json={"action": "reassign", "target": "mizuno", "reason": " "}, headers=h)  # fmt: skip
    assert r.status_code == 409  # 理由がない
    r = await client.post("/api/admin/cases/REQ-2026-0525/corrections",
                          json={"action": "unlock", "reason": "テスト"}, headers=h)  # fmt: skip
    assert r.status_code == 409  # いまの状態ではできない
    r = await client.post("/api/admin/cases/REQ-2026-0525/corrections",
                          json={"action": "reassign", "target": "mizuno", "reason": "北村が休暇のため"}, headers=h)  # fmt: skip
    assert r.status_code == 200
    async with get_sessionmaker()() as db:
        case = await db.scalar(select(Case).where(Case.case_no == "REQ-2026-0525"))
        users = {u.login: u for u in (await db.scalars(select(User))).all()}
        assert case is not None and case.buyer_id == users["mizuno"].id
        n = await db.scalar(
            select(Notification).where(Notification.user_id == users["mizuno"].id,
                                       Notification.kind == "admin.reassign")
        )  # fmt: skip
        assert n is not None and "北村が休暇のため" in n.text
    js = (await client.get("/api/admin/audit/judgments", headers=h)).json()
    assert any(j["kind"] == "correction" and j["text"] == "北村が休暇のため" for j in js)
    # 元に戻す
    r = await client.post("/api/admin/cases/REQ-2026-0525/corrections",
                          json={"action": "reassign", "target": "kitamura", "reason": "復帰"}, headers=h)  # fmt: skip
    assert r.status_code == 200
