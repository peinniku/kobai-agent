"""仕入先シミュレータ：依頼に原本で返す・照会にシナリオで返す・自動／手動・止めて手で返す、
と購買の側での取り込み（依頼 → 返信 → 振り分け → 回答済み）までを通す。"""

from __future__ import annotations

from datetime import date, timedelta
from email.message import EmailMessage
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.mail import intake, transport
from app.models import Case, Inquiry, Rfq
from app.seed.dates import DateMapper
from app.simulator import replies
from app.simulator.main import Engine
from tests.api.conftest import login

CASE = "REQ-2026-0541"


def _rfq_to(addr: str, case_no: str = CASE, kind: str = "rfq") -> EmailMessage:
    return transport.build(
        transport.Outgoing(
            from_name="北村 蓮（朝凪精密工業株式会社）", from_addr="kitamura@asanagi-seimitsu.example.jp",
            to_name="", to_addr=addr, subject=f"[{case_no}] お見積りのお願い", body="…",
            case_no=case_no, kind=kind,
        ),
        "asanagi-seimitsu.example.jp",
    )  # fmt: skip


def _engine(tmp_path: Path, delay: int = 10) -> Engine:
    s = get_settings().model_copy(
        update={"sim_state_path": tmp_path / "state.json", "sim_delay_seconds": delay}
    )
    e = Engine(s)
    anchor = replies.world().company.anchor
    e._shift = DateMapper(anchor, anchor)  # pyright: ignore[reportPrivateUsage]
    return e


def test_rfq_reply_attaches_the_quote_in_the_suppliers_format() -> None:
    w = replies.world()
    inc = replies.incoming_of(_rfq_to("aoki@aoba-is.example.jp"))
    same = DateMapper(w.company.anchor, w.company.anchor)
    r = replies.rfq_reply(inc, w.supplier("SUP-101"), same)
    assert [n for n, _ in r.attachments] == ["AIS-Q26-0418.xlsx"]
    assert "北村 様" in r.body and r.subject.startswith("Re: [REQ-2026-0541]")
    msg = replies.build(inc, w.supplier("SUP-101"), r)
    assert (
        msg["In-Reply-To"] == inc.message_id
        and msg["From"].addresses[0].addr_spec == "aoki@aoba-is.example.jp"
    )

    en = replies.rfq_reply(replies.incoming_of(_rfq_to("e.carter@globaltechsupply.example.jp")),
                           w.supplier("SUP-110"), same)  # fmt: skip
    assert not en.attachments and "GTS-QT-26-1187" in en.body  # 本文そのものが見積


def test_inquiry_reply_follows_the_scenario_and_shifts_dates() -> None:
    w = replies.world()
    case = w.case("REQ-2026-0525")
    plus7 = lambda d: d + timedelta(days=7)  # noqa: E731
    assert (
        replies.scenario_text(case, "default", "SUP-109", plus7) == "10月16日着でお届け可能です。"
    )
    assert (
        replies.scenario_text(case, "shipping_flips", "SUP-114", plus7)
        == "送料は9,000円（税抜）となります。"
    )
    inc = replies.incoming_of(_rfq_to("yasuda@safetyworks.example.jp", "REQ-2026-0525", "inquiry"))
    r = replies.inquiry_reply(inc, w.supplier("SUP-109"), "late_delivery", lambda d: d)
    assert "最短で10月20日着となります。" in r.body and not r.attachments


async def test_auto_reply_waits_and_can_be_held(tmp_path: Path) -> None:
    sent: list[EmailMessage] = []
    transport.use_sender(lambda _s, m: sent.append(m))
    try:
        e = _engine(tmp_path, delay=10)
        a = e.accept("mp-1", _rfq_to("aoki@aoba-is.example.jp"))
        b = e.accept("mp-2", _rfq_to("sano@technolink.example.jp"))
        assert a and b and a.status == b.status == "scheduled" and a.reply_at
        assert await e.due() == 0  # 待ち時間の間は返さない
        b.status, b.reply_at = "waiting", None  # 止めて手で返す
        a.reply_at = "2000-01-01T00:00:00+00:00"
        assert await e.due() == 1 and a.status == "replied" and a.by == "auto"
        assert len(sent) == 1 and b.status == "waiting"

        e.store.state.modes["SUP-109"] = "manual"
        c = e.accept("mp-3", _rfq_to("yasuda@safetyworks.example.jp", "REQ-2026-0525", "inquiry"))
        assert c and c.status == "waiting" and c.reply_at is None  # 手動の仕入先は待つ
        assert e.accept("mp-4", intake.parse(sent[0].as_bytes())) is None  # 仕入先の返信は受けない
        e.store.save()
        assert Engine(e.settings).store.state.item(c.id) is not None  # 状態はファイルに残る
    finally:
        transport.use_sender(transport._send_sync)  # pyright: ignore[reportPrivateUsage]


async def test_request_reply_decline_round_trip(client: AsyncClient, tmp_path: Path) -> None:
    """購買が依頼 → シミュレータが返信・辞退 → 購買が振り分けて、依頼に回答・辞退の印。"""
    out: list[EmailMessage] = []
    transport.use_sender(lambda _s, m: out.append(m))
    h = await login(client, "kitamura")
    try:
        drafts = (await client.post(f"/api/cases/{CASE}/rfq/drafts",
                                    json={"suppliers": ["SUP-101", "SUP-102"]}, headers=h)).json()  # fmt: skip
        r = await client.post(
            f"/api/cases/{CASE}/rfq/send",
            json={"due_on": (date.today() + timedelta(days=7)).isoformat(),
                  "mails": [{k: d[k] for k in ("supplier_code", "subject", "body")} for d in drafts]},
            headers=h,
        )  # fmt: skip
        assert r.status_code == 200, r.text
        assert all(m["X-Kobai-Kind"] == "rfq" for m in out)

        e = _engine(tmp_path, delay=0)
        items = [e.accept(f"mp-{i}", intake.parse(m.as_bytes())) for i, m in enumerate(out)]
        assert all(items)
        out.clear()
        a, b = items[0], items[1]
        assert a and b
        await e.send(a, await e.draft(a), by="auto")
        await e.send(b, replies.decline_reply(e.incoming(b), replies.world().supplier("SUP-102")),
                     by="manual", declined=True)  # fmt: skip
    finally:
        transport.use_sender(transport._send_sync)  # pyright: ignore[reportPrivateUsage]

    keys: list[str] = []
    async with get_sessionmaker()() as db:
        for m in out:
            got = await intake.intake(db, m.as_bytes(), settings=get_settings())
            assert got is not None
            keys += got.quote_keys
        await db.commit()
    assert len(keys) == 1  # アオバの見積書だけが読み取りに回る（辞退は回らない）

    st = (await client.get(f"/api/cases/{CASE}/rfq", headers=h)).json()
    rows = {
        q["supplier_code"]: (q["answered_at"] is not None, q["declined"]) for q in st["requests"]
    }
    assert rows == {"SUP-101": (True, False), "SUP-102": (True, True)}
    case = (await client.get(f"/api/cases/{CASE}", headers=h)).json()
    assert case["status"] == "comparing"  # 全社から返った（1 社は辞退）

    for k in keys:
        await client.post(f"/api/cases/{CASE}/quotes/{k}/cancel", headers=h)
    async with get_sessionmaker()() as db:
        c = await db.scalar(select(Case).where(Case.case_no == CASE))
        assert c is not None
        c.status = "received"
        await db.execute(delete(Rfq).where(Rfq.case_id == c.id))
        await db.commit()


async def test_inquiry_loop_fills_missing_fields_and_can_undo(
    client: AsyncClient, tmp_path: Path
) -> None:
    """0525：照会 → シミュレータが既定のシナリオで回答 → AI が読んで補う → 推薦が出る → 取り消せる。"""
    from app.modules.mail.router import _read_answer  # pyright: ignore[reportPrivateUsage]

    case_no = "REQ-2026-0525"
    h = await login(client, "kitamura")
    st = (await client.get(f"/api/cases/{case_no}/inquiries", headers=h)).json()
    assert [(n["quote_key"], n["fields"]) for n in st["needs"]] == [
        ("Q-0525-01", ["delivery"]),
        ("Q-0525-02", ["shipping"]),
    ]
    drafts = (
        await client.post(f"/api/cases/{case_no}/inquiries/drafts", json={}, headers=h)
    ).json()
    assert (
        "■ 納期（貴社から当社への着荷日）" in drafts[0]["body"]
        and "SW-26-1033" in drafts[0]["body"]
    )
    assert "■ 送料（金額、または送料込みかどうか）" in drafts[1]["body"]

    out: list[EmailMessage] = []
    transport.use_sender(lambda _s, m: out.append(m))
    try:
        r = await client.post(
            f"/api/cases/{case_no}/inquiries/send",
            json={"mails": [{k: d[k] for k in ("quote_key", "subject", "body")} for d in drafts]},
            headers=h,
        )
        assert r.status_code == 200, r.text
        assert (await client.get(f"/api/cases/{case_no}", headers=h)).json()[
            "status"
        ] == "inquiring"
        e = _engine(tmp_path, delay=0)
        items = [e.accept(f"q-{i}", intake.parse(m.as_bytes())) for i, m in enumerate(out)]
        out.clear()
        for it in items:
            assert it is not None and it.kind == "inquiry"
            await e.send(it, await e.draft(it), by="auto")
    finally:
        transport.use_sender(transport._send_sync)  # pyright: ignore[reportPrivateUsage]

    async with get_sessionmaker()() as db:
        got = [await intake.intake(db, m.as_bytes(), settings=get_settings()) for m in out]
        await db.commit()
    for g in got:
        assert g is not None and g.mail.kind == "answer" and g.answer_to and not g.quote_keys
        await _read_answer(case_no, g.mail.id, g.answer_to)

    st = (await client.get(f"/api/cases/{case_no}/inquiries", headers=h)).json()
    assert [(i["status"], [a["label"] for a in i["applied"]]) for i in st["inquiries"]] == [
        ("applied", ["納期 10/9着"]),
        ("applied", ["送料 6,600 円"]),
    ]
    ev = (await client.get(f"/api/cases/{case_no}/evaluation", headers=h)).json()
    assert (
        ev["recommendation"]["quote_id"] == "Q-0525-02" and ev["recommendation"]["total"] == 154_600
    )
    marks = {q["id"]: [(m["path"], m["quote"]) for m in q["inquired"]] for q in ev["quotes"]}
    assert marks["Q-0525-02"] == [("shipping", "送料は6,600円（税抜）となります。")]
    assert (await client.get(f"/api/cases/{case_no}", headers=h)).json()["status"] == "comparing"

    # 取り消すと送料は記載なしに戻り、推薦は保留に戻る
    uni = st["inquiries"][1]["id"]
    r = await client.post(f"/api/cases/{case_no}/inquiries/{uni}/undo", headers=h)
    assert r.status_code == 200
    ev = (await client.get(f"/api/cases/{case_no}/evaluation", headers=h)).json()
    assert ev["recommendation"]["hold"] is True

    # 後片付け：もう一方も取り消し、照会の記録を消す
    await client.post(f"/api/cases/{case_no}/inquiries/{st['inquiries'][0]['id']}/undo", headers=h)
    async with get_sessionmaker()() as db:
        c = await db.scalar(select(Case).where(Case.case_no == case_no))
        assert c is not None
        await db.execute(delete(Inquiry).where(Inquiry.case_id == c.id))
        c.status = "comparing"
        await db.commit()
