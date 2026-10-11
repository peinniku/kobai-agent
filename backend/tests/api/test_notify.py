"""通知と自動更新（docs/m6_operations.md §3）：誰に何を知らせるか、通知の一覧と既読、配信の範囲。"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.db import get_sessionmaker
from app.models import Case, CaseEvent, Notification, User
from app.notify.broker import Broker, Viewer
from app.notify.rules import CaseFacts, notes_for
from tests.api.conftest import login

FACTS = CaseFacts("REQ-2026-0525", "ニトリル手袋", buyer_id=2, requester_id=11)


def test_rules_pick_recipients_and_skip_the_actor() -> None:
    n = notes_for("application.submitted", {"amount": 154600, "approver": 3}, 2, FACTS)
    assert [(x.user_id, x.tone, x.text) for x in n] == [
        (3, "action", "承認の依頼：ニトリル手袋（154,600 円）")
    ]
    n = notes_for("approval.approved", {"amount": 154600}, 3, FACTS)
    assert {x.user_id for x in n} == {2, 11}  # 担当と依頼者
    n = notes_for(
        "approval.step_approved", {"tier": "T1", "next": "T2", "next_approver": 4}, 3, FACTS
    )
    assert [x.user_id for x in n] == [4, 2]
    assert notes_for("quote.confirmed", {}, 2, FACTS) == []  # 自分の操作は知らせない
    assert notes_for("case.assigned", {}, 2, FACTS) == []  # 担当が自分で割り当てたなら知らせない
    n = notes_for("quote.read", {"ok": True, "supplier_name": "ユニ保安用品株式会社"}, None, FACTS)
    assert n[0].text == "ユニ保安用品の見積を読み取りました。値を確かめてください"


async def _event(case_no: str, type_: str, actor: str, data: dict[str, object]) -> int:
    async with get_sessionmaker()() as db:
        case = await db.scalar(select(Case).where(Case.case_no == case_no))
        who = await db.scalar(select(User).where(User.login == actor))
        assert case and who
        ev = CaseEvent(case_id=case.id, actor_id=who.id, type=type_, data=data)
        db.add(ev)
        await db.commit()
        return ev.id


async def test_writing_an_event_notifies_and_can_be_read(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    before = (await client.get("/api/notifications", headers=h)).json()["unread"]
    ev = await _event(
        "REQ-2026-0525", "approval.returned", "okada", {"tier": "T1", "comment": "理由を具体的に"}
    )
    got = (await client.get("/api/notifications", headers=h)).json()
    assert got["unread"] == before + 1
    top = got["items"][0]
    assert (top["text"], top["tone"], top["case_no"]) == (
        "購買課長が差し戻しました：「理由を具体的に」",
        "warn",
        "REQ-2026-0525",
    )
    r = await client.post("/api/notifications/read", json={"ids": [top["id"]]}, headers=h)
    assert r.json()["unread"] == before and r.json()["items"][0]["read"] is True
    # 差し戻した本人（岡田）には届かない
    okada = await login(client, "okada")
    assert all(
        i["id"] != top["id"]
        for i in (await client.get("/api/notifications", headers=okada)).json()["items"]
    )
    async with get_sessionmaker()() as db:
        await db.execute(delete(CaseEvent).where(CaseEvent.id == ev))
        await db.commit()


async def test_broker_sends_case_events_only_to_people_who_can_see_the_case() -> None:
    ev = await _event("REQ-2026-0525", "quote.confirmed", "kitamura", {"quote": "Q-0525-01"})
    async with get_sessionmaker()() as db:
        n = await db.scalar(select(Notification).where(Notification.event_id == ev))
        assert n is None  # 本人の操作なので通知はない
        users = {u.login: u for u in (await db.scalars(select(User))).all()}
    b = Broker()
    mizuno = b.subscribe(Viewer(users["mizuno"].id, "buyer", users["mizuno"].department_code))
    qa = b.subscribe(
        Viewer(users["takano"].id, "requester", users["takano"].department_code)
    )  # 品質保証課＝0525 の部門
    ga = b.subscribe(
        Viewer(users["koike"].id, "requester", users["koike"].department_code)
    )  # 総務課
    await b.dispatch({"kind": "case", "id": ev})
    assert mizuno.queue.qsize() == 1 and qa.queue.qsize() == 1 and ga.queue.qsize() == 0
    kind, id_, data = mizuno.queue.get_nowait()
    assert (kind, id_, data["case_no"], data["type"]) == (
        "case",
        ev,
        "REQ-2026-0525",
        "quote.confirmed",
    )
    async with get_sessionmaker()() as db:
        await db.execute(delete(CaseEvent).where(CaseEvent.id == ev))
        await db.commit()


async def test_seed_writes_no_notifications() -> None:
    async with get_sessionmaker()() as db:
        n = await db.scalar(
            select(Notification).join(CaseEvent).where(CaseEvent.type == "case.assigned")
        )
    assert n is None
