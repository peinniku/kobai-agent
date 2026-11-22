"""メールの送受信：送るメールの形・振り分け（返信先／件名／振り分け待ち）・重複・API。

データベースはテスト全体で共有するので、受け付けた見積は最後に取り消す。
"""

from __future__ import annotations

from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.mail import intake, transport
from app.mail.mailpit import Mailpit
from app.models import Case, CaseEvent, CaseQuote, MailMessage, Rfq, Supplier
from tests.api.conftest import login

CASE = "REQ-2026-0525"  # 担当：北村


def _reply(
    frm: str, subject: str, *, in_reply_to: str | None = None, attach: bool = False
) -> bytes:
    msg = EmailMessage()
    msg["From"] = frm
    msg["To"] = "kitamura@asanagi-seimitsu.example.jp"
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="supplier.example.jp")
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content("お見積りをお送りします。")
    if attach:
        msg.add_attachment(
            "品名,数量,単価\nボルト,100,120\n".encode(),
            maintype="text", subtype="csv", filename="見積書.csv",
        )  # fmt: skip
    return msg.as_bytes()


async def _supplier() -> Supplier:
    async with get_sessionmaker()() as db:
        s = await db.scalar(select(Supplier).order_by(Supplier.code).limit(1))
        assert s is not None
        return s


async def _sent_rfq(supplier: Supplier) -> str:
    """こちらから送った見積依頼を 1 通置いて、その Message-ID を返す。"""
    mid = make_msgid(domain=get_settings().mail_domain)
    async with get_sessionmaker()() as db:
        case = await db.scalar(select(Case).where(Case.case_no == CASE))
        assert case is not None
        db.add(MailMessage(
            direction="out", kind="rfq", status="sent", case_id=case.id,
            supplier_code=supplier.code, from_addr="kitamura@asanagi-seimitsu.example.jp",
            to_addr=supplier.contact_email, subject=f"[{CASE}] お見積りのお願い", body="…",
            message_id=mid,
        ))  # fmt: skip
        await db.commit()
    return mid


async def _take(raw: bytes) -> intake.Received | None:
    async with get_sessionmaker()() as db:
        r = await intake.intake(db, raw, settings=get_settings())
        await db.commit()
        return r


def test_outgoing_mail_carries_case_and_thread_headers() -> None:
    sent: list[EmailMessage] = []
    transport.use_sender(lambda _s, m: sent.append(m))
    try:
        msg = transport.build(
            transport.Outgoing(
                from_name="北村",
                from_addr="kitamura@asanagi-seimitsu.example.jp",
                to_name="東邦",
                to_addr="sales@toho.example.jp",
                subject=f"[{CASE}] お見積りのお願い",
                body="本文",
                case_no=CASE,
                in_reply_to="<a@b>",
            ),
            "asanagi-seimitsu.example.jp",
        )
        import asyncio

        asyncio.run(transport.send(get_settings(), msg))
    finally:
        transport.use_sender(transport._send_sync)  # pyright: ignore[reportPrivateUsage]
    [m] = sent
    assert m["X-Kobai-Case"] == CASE
    assert str(m["Message-ID"]).endswith("@asanagi-seimitsu.example.jp>")
    assert m["In-Reply-To"] == "<a@b>" and m["References"] == "<a@b>"


async def test_reply_to_our_request_is_routed_and_read_as_quote(client: AsyncClient) -> None:
    s = await _supplier()
    mid = await _sent_rfq(s)
    r = await _take(_reply(s.contact_email, "Re: お見積りのお願い", in_reply_to=mid, attach=True))
    assert r is not None
    assert (r.mail.kind, r.mail.status, r.mail.supplier_code) == ("quote", "ingested", s.code)
    assert r.mail.reply_to_id is not None and len(r.quote_keys) == 1
    assert r.mail.attachments[0]["filename"] == "見積書.csv"

    h = await login(client, "kitamura")
    rows = (await client.get(f"/api/cases/{CASE}/mails", headers=h)).json()
    assert [(m["direction"], m["kind"]) for m in rows[-2:]] == [("out", "rfq"), ("in", "quote")]
    assert rows[-1]["supplier_name"] == s.name

    quotes = (await client.get(f"/api/cases/{CASE}/quotes", headers=h)).json()
    assert any(q["key"] == r.quote_keys[0] for q in quotes)
    await client.post(f"/api/cases/{CASE}/quotes/{r.quote_keys[0]}/cancel", headers=h)


async def test_subject_tag_routes_without_thread_headers() -> None:
    s = await _supplier()
    r = await _take(_reply(s.contact_email, f"ご質問の件 [{CASE}]"))
    assert r is not None and r.mail.case_id is not None
    assert (r.mail.kind, r.mail.status, r.quote_keys) == ("other", "noted", [])


async def test_duplicates_and_our_own_mail_are_skipped() -> None:
    s = await _supplier()
    raw = _reply(s.contact_email, f"[{CASE}] 再送")
    assert await _take(raw) is not None
    assert await _take(raw) is None
    own = _reply(f"kitamura@{get_settings().mail_domain}", f"[{CASE}] 控え")
    assert await _take(own) is None


async def test_unknown_mail_waits_and_can_be_assigned(client: AsyncClient) -> None:
    r = await _take(_reply("someone@unknown.example.jp", "資料送付"))
    assert r is not None and r.mail.status == "unrouted" and r.mail.case_id is None

    h = await login(client, "kitamura")
    waiting = (await client.get("/api/mail/unrouted", headers=h)).json()
    assert any(m["id"] == r.mail.id for m in waiting)

    a = await client.post(
        f"/api/mail/{r.mail.id}/assign", json={"case_no": CASE, "as_quote": False}, headers=h
    )
    assert a.status_code == 200 and a.json()["case_no"] == CASE and a.json()["status"] == "noted"
    again = await client.post(
        f"/api/mail/{r.mail.id}/assign", json={"case_no": CASE, "as_quote": False}, headers=h
    )
    assert again.status_code == 409

    approver = await login(client, "okada")
    assert (await client.get("/api/mail/unrouted", headers=approver)).status_code == 403


async def test_webhook_and_fetch_take_mail_from_mailpit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _supplier()
    box = {
        "mp-1": _reply(s.contact_email, f"[{CASE}] 納期のご連絡"),
        "mp-2": _reply(s.contact_email, f"[{CASE}] 追記"),
    }

    async def raw(_self: Mailpit, mailpit_id: str) -> bytes:
        return box[mailpit_id]

    async def recent(_self: Mailpit, limit: int = 100) -> list[Any]:
        from app.mail.mailpit import summary_of

        return [
            summary_of({"ID": k, "MessageID": intake.parse(v)["Message-ID"].strip("<>"),
                        "From": {"Address": s.contact_email}})
            for k, v in box.items()
        ]  # fmt: skip

    monkeypatch.setattr(Mailpit, "raw", raw)
    monkeypatch.setattr(Mailpit, "recent", recent)
    from app.modules.mail import router

    monkeypatch.setattr(router, "RESYNC_SECONDS", 0)

    # 知らせは 1 通分でも、まだ取り込んでいないものは全部取る（Mailpit は知らせをまとめることがある）
    r = await client.post(
        "/api/mail/webhook", json={"ID": "mp-1", "From": {"Address": s.contact_email}}
    )
    assert r.status_code == 204
    h = await login(client, "kitamura")
    rows = (await client.get(f"/api/cases/{CASE}/mails", headers=h)).json()
    assert {"[REQ-2026-0525] 納期のご連絡", "[REQ-2026-0525] 追記"} <= {m["subject"] for m in rows}
    assert (await client.post("/api/mail/fetch", headers=h)).json() == {"received": 0}


async def test_webhook_token_is_checked(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.mail import router

    locked = get_settings().model_copy(update={"mail_webhook_token": "secret"})
    monkeypatch.setattr(router, "get_settings", lambda: locked)
    r = await client.post("/api/mail/webhook?token=wrong", json={"ID": "x"})
    assert r.status_code == 403


# ---- 見積依頼 ----------------------------------------------------------------------

RFQ_CASE = "REQ-2026-0541"  # 受付・担当：北村・見込額 56 万円（3 社必要）


async def test_rfq_candidates_follow_articles_6_7_and_10(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    st = (await client.get(f"/api/cases/{RFQ_CASE}/rfq", headers=h)).json()
    assert (st["estimate"], st["needed"], st["can_send"]) == (560_000, 3, True)
    codes = [c["code"] for c in st["candidates"]]
    assert set(codes) == {"SUP-101", "SUP-102", "SUP-103", "SUP-110"}  # 取引中・IT-PER を扱う
    notes = {c["code"]: c["note"] for c in st["candidates"]}
    assert notes["SUP-103"] and "基準未満" in notes["SUP-103"] and codes[-1] == "SUP-103"
    assert {c["code"]: c["language"] for c in st["candidates"]}["SUP-110"] == "en"

    approver = await login(client, "okada")
    st2 = (await client.get(f"/api/cases/{RFQ_CASE}/rfq", headers=approver)).json()
    assert st2["can_send"] is False
    r = await client.post(
        f"/api/cases/{RFQ_CASE}/rfq/drafts", json={"suppliers": ["SUP-101"]}, headers=approver
    )
    assert r.status_code == 403


async def test_rfq_drafts_are_templates_in_the_suppliers_language(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    r = await client.post(
        f"/api/cases/{RFQ_CASE}/rfq/drafts",
        json={"suppliers": ["SUP-101", "SUP-110"], "due_on": "2026-10-08"},
        headers=h,
    )
    ja, en = r.json()
    assert ja["subject"].startswith(f"[{RFQ_CASE}] お見積りのお願い")
    for s in (
        "青木 翼 様",
        "■ 数量：20 台",
        "USB-C 入力（65W 給電対応）",
        "2026 年 10 月 8 日（木）",
    ):
        assert s in ja["body"], s
    assert en["language"] == "en" and "Request for Quotation" in en["subject"]
    assert "Dear Emily Carter" in en["body"] and "Thursday, October 8, 2026" in en["body"]
    assert (
        "This is Ren Kitamura from the Purchasing Section of Asanagi Seimitsu Kogyo" in en["body"]
    )
    assert "24-inch LCD monitor x 20" in en["subject"] and "Quantity: 20 units" in en["body"]
    bad = await client.post(
        f"/api/cases/{RFQ_CASE}/rfq/drafts", json={"suppliers": ["SUP-112"]}, headers=h
    )
    assert bad.status_code == 422  # 取引停止・品類外は依頼できない


async def test_rfq_send_records_requests_and_answers_close_them(client: AsyncClient) -> None:
    sent: list[EmailMessage] = []
    transport.use_sender(lambda _s, m: sent.append(m))
    h = await login(client, "kitamura")
    try:
        drafts = (
            await client.post(
                f"/api/cases/{RFQ_CASE}/rfq/drafts",
                json={"suppliers": ["SUP-101", "SUP-102"]},
                headers=h,
            )
        ).json()
        r = await client.post(
            f"/api/cases/{RFQ_CASE}/rfq/send",
            json={
                "due_on": "2026-10-08",
                "mails": [
                    {
                        "supplier_code": d["supplier_code"],
                        "subject": d["subject"],
                        "body": d["body"] + "\n追伸：至急でお願いします。",
                    }
                    for d in drafts
                ],
            },
            headers=h,
        )
    finally:
        transport.use_sender(transport._send_sync)  # pyright: ignore[reportPrivateUsage]
    assert r.status_code == 200, r.text
    st = r.json()
    assert [q["supplier_code"] for q in st["requests"]] == ["SUP-101", "SUP-102"]
    assert all(q["answered_at"] is None for q in st["requests"])
    assert [m["X-Kobai-Case"] for m in sent] == [RFQ_CASE, RFQ_CASE]
    assert "追伸：至急でお願いします。" in sent[0].get_content()  # 直した本文で送る

    case = (await client.get(f"/api/cases/{RFQ_CASE}", headers=h)).json()
    assert case["status"] == "collecting"

    # SUP-101 が依頼メールに返信（添付の見積）→ 依頼に回答の印
    s101 = sent[0]
    got = await _take(
        _reply("aoki@aoba-is.example.jp", "Re: " + str(s101["Subject"]),
               in_reply_to=str(s101["Message-ID"]), attach=True)
    )  # fmt: skip
    assert got is not None and got.mail.kind == "quote" and got.mail.supplier_code == "SUP-101"
    st = (await client.get(f"/api/cases/{RFQ_CASE}/rfq", headers=h)).json()
    answered = {q["supplier_code"]: q["answered_at"] is not None for q in st["requests"]}
    assert answered == {"SUP-101": True, "SUP-102": False}

    # 後片付け：見積を取り消し、案件を受付に戻す
    for k in got.quote_keys:
        await client.post(f"/api/cases/{RFQ_CASE}/quotes/{k}/cancel", headers=h)
    async with get_sessionmaker()() as db:
        c = await db.scalar(select(Case).where(Case.case_no == RFQ_CASE))
        assert c is not None
        c.status = "received"
        await db.execute(delete(Rfq).where(Rfq.case_id == c.id))
        await db.commit()


async def test_routing_never_guesses() -> None:
    """振り分けの評価（docs/m5_mail.md §10）：件名を書き換えた返信はヘッダで、目印が当てにならないものは人へ。"""
    s = await _supplier()
    mid = await _sent_rfq(s)
    # 件名を書き換えても（案件番号なし）、返信先のヘッダで振り分ける
    r1 = await _take(_reply(s.contact_email, "お見積書送付の件", in_reply_to=mid, attach=False))
    assert r1 is not None and r1.mail.case_id is not None and r1.mail.reply_to_id is not None
    # References の途中にだけこちらの Message-ID がある返信も同じ
    msg = intake.parse(_reply(s.contact_email, "Fw: 見積"))
    del msg["References"]
    msg["References"] = f"<other@x.example.jp> {mid}"
    r2 = await _take(msg.as_bytes())
    assert r2 is not None and r2.mail.case_id is not None
    # 存在しない案件番号の件名は、推測せず振り分け待ちへ
    r3 = await _take(_reply(s.contact_email, "[REQ-2026-9999] 見積"))
    assert r3 is not None and r3.mail.status == "unrouted" and r3.mail.case_id is None
    # 後片付け：読み取りに回した見積を取り消す
    async with get_sessionmaker()() as db:
        for r in (r1, r2):
            for q in (
                await db.scalars(select(CaseQuote).where(CaseQuote.key.in_(r.quote_keys)))
            ).all():
                q.status = "cancelled"
        await db.commit()


async def test_overdue_requests_can_be_reminded(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """回答期限を過ぎた依頼に催促を送ると、元の依頼への返信として届き、期限が延びる。"""
    from datetime import date

    from app.core import clock

    monkeypatch.setattr(clock, "today", lambda: date(2026, 12, 1))
    async with get_sessionmaker()() as db:  # ほかのテストが見るシードは、終わったら元に戻す
        case = await db.scalar(select(Case).where(Case.case_no == "REQ-2026-0538"))
        assert case is not None
        rows = (await db.scalars(select(Rfq).where(Rfq.case_id == case.id))).all()
        before = {r.id: (r.due_on, r.overdue_at) for r in rows}
    sent: list[EmailMessage] = []
    transport.use_sender(lambda _s, m: sent.append(m))
    h = await login(client, "kitamura")
    try:
        early = await client.post(
            "/api/cases/REQ-2026-0538/rfq/remind", json={"due_on": "2026-12-01"}, headers=h
        )
        r = await client.post(
            "/api/cases/REQ-2026-0538/rfq/remind", json={"due_on": "2026-12-04"}, headers=h
        )
        again = await client.post(
            "/api/cases/REQ-2026-0538/rfq/remind", json={"due_on": "2026-12-04"}, headers=h
        )
    finally:
        transport.use_sender(transport._send_sync)  # pyright: ignore[reportPrivateUsage]
    assert early.status_code == 422  # 新しい期限は明日以降
    assert r.status_code == 200, r.text
    open_ = [q for q in r.json()["requests"] if not q["answered_at"]]
    assert open_ and all(q["due_on"] == "2026-12-04" for q in open_)
    assert len(sent) == len(open_)
    assert all(
        m["Subject"].startswith("【再送】") and m["In-Reply-To"] and m["X-Kobai-Kind"] == "rfq"
        for m in sent
    )
    assert again.status_code == 409  # もう期限切れの依頼はない
    other = await login(client, "mizuno")
    assert (
        await client.post(
            "/api/cases/REQ-2026-0538/rfq/remind", json={"due_on": "2026-12-04"}, headers=other
        )
    ).status_code == 403
    async with get_sessionmaker()() as db:
        for r in (await db.scalars(select(Rfq).where(Rfq.id.in_(before)))).all():
            r.due_on, r.overdue_at = before[r.id]
        await db.execute(delete(MailMessage).where(MailMessage.subject.startswith("【再送】")))
        await db.execute(delete(CaseEvent).where(CaseEvent.type == "rfq.reminded"))
        await db.commit()


async def test_all_declined_keeps_collecting(client: AsyncClient) -> None:
    """依頼した全社が辞退したら、比較へ進めず回収中のまま（ほかの仕入先に依頼できる）。"""
    from app.mail import rfq

    async with get_sessionmaker()() as db:
        case = await db.scalar(select(Case).where(Case.case_no == "REQ-2026-0538"))
        assert case is not None and case.status == "collecting"
        rows = (await db.scalars(select(Rfq).where(Rfq.case_id == case.id))).all()
        mail = MailMessage(direction="in", kind="other", status="noted", case_id=case.id,
                           from_addr="x@example.jp", to_addr="y@example.jp", subject="辞退", body="辞退します")  # fmt: skip
        db.add(mail)
        await db.flush()
        for r in rows:
            await rfq.mark_answered(db, case, r.supplier_code, mail, declined=True)
        assert case.status == "collecting"
        await db.rollback()


async def test_simulator_reply_is_read_from_the_recording_without_a_key(
    client: AsyncClient,
) -> None:
    """シミュレータが返したデモの原本は、基準日の原本に結びつけて記録済みの読み取りを引く（キーなしで流れる）。"""
    from datetime import date, timedelta

    from app.docgen import render
    from app.ingest import service as ingest
    from app.models import AppMeta
    from app.seed.dates import DateMapper
    from app.simulator.replies import case_of, quote_for, world

    async with get_sessionmaker()() as db:
        meta = await db.get(AppMeta, "demo")
        assert meta is not None
        anchor = date.fromisoformat(meta.value["anchor"])
        mapper = DateMapper(anchor, anchor + timedelta(days=int(meta.value["shift_days"])))
    cf = case_of("REQ-2026-0541")
    assert cf is not None
    s = world().supplier("SUP-101")
    doc = render(world(), cf, quote_for(cf, s), mapper)

    msg = EmailMessage()
    msg["From"] = s.contact.email
    msg["To"] = "kitamura@asanagi-seimitsu.example.jp"
    msg["Subject"] = "Re: [REQ-2026-0541] お見積りのお願い"
    msg["Message-ID"] = make_msgid(domain="aoba-is.example.jp")
    msg.set_content("見積書を添付いたします。")
    msg.add_attachment(
        doc.content, maintype="application", subtype="octet-stream", filename=doc.filename
    )
    r = await _take(msg.as_bytes())
    assert r is not None and len(r.quote_keys) == 1
    async with get_sessionmaker()() as db:
        case = await db.scalar(select(Case).where(Case.case_no == "REQ-2026-0541"))
        assert case is not None
        _, d, _ = await ingest.rows_for(db, case, r.quote_keys[0])
        assert (
            d.fixture and d.fixture["anchor_sha256"] == render(world(), cf, quote_for(cf, s)).sha256
        )
        ext = await ingest.read(db, case, r.quote_keys[0], settings=get_settings(), mode="replay")
        await db.commit()
        assert ext.status == "review" and ext.source == "replay"
    h = await login(client, "kitamura")
    await client.post(f"/api/cases/REQ-2026-0541/quotes/{r.quote_keys[0]}/cancel", headers=h)


def test_mail_body_match_ignores_line_endings() -> None:
    """本文で届いた見積は、改行が CRLF になっていても同じ原本とみなす。"""
    from app.ingest.demo_link import _body  # pyright: ignore[reportPrivateUsage]

    m = EmailMessage()
    m.set_content("Dear Kitamura-san,\n\nQuotation No.: X\n")
    crlf = m.as_bytes().replace(b"\n", b"\r\n")
    assert _body(crlf) == _body(m.as_bytes()) == "Dear Kitamura-san,\n\nQuotation No.: X"
