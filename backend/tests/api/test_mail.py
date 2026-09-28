"""メールの送受信：送るメールの形・振り分け（返信先／件名／振り分け待ち）・重複・API。

データベースはテスト全体で共有するので、受け付けた見積は最後に取り消す。
"""

from __future__ import annotations

from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.mail import intake, transport
from app.mail.mailpit import Mailpit
from app.models import Case, MailMessage, Supplier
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

    r = await client.post(
        "/api/mail/webhook", json={"ID": "mp-1", "From": {"Address": s.contact_email}}
    )
    assert r.status_code == 204
    h = await login(client, "kitamura")
    got = (await client.post("/api/mail/fetch", headers=h)).json()
    assert got == {"received": 1}  # mp-1 は Webhook で取り込み済み
    assert (await client.post("/api/mail/fetch", headers=h)).json() == {"received": 0}


async def test_webhook_token_is_checked(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.mail import router

    locked = get_settings().model_copy(update={"mail_webhook_token": "secret"})
    monkeypatch.setattr(router, "get_settings", lambda: locked)
    r = await client.post("/api/mail/webhook?token=wrong", json={"ID": "x"})
    assert r.status_code == 403
