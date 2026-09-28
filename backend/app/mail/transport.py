"""メールを作って送る（Mailpit の SMTP へ）。docs/m5_mail.md §3。

返信を案件に振り分けられるよう、件名に案件番号を入れ、`X-Kobai-Case` と `Message-ID` を付ける。
送信は標準の smtplib を別スレッドで呼ぶ（送るのは手元の Mailpit だけなので十分）。
"""

from __future__ import annotations

import asyncio
import smtplib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid

from app.core.config import Settings


@dataclass
class Outgoing:
    from_name: str
    from_addr: str
    to_name: str
    to_addr: str
    subject: str
    body: str
    case_no: str
    in_reply_to: str | None = None
    kind: str | None = None  # rfq / inquiry（仕入先シミュレータが何への返信かを知るため）


def build(mail: Outgoing, domain: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((mail.from_name, mail.from_addr))
    msg["To"] = formataddr((mail.to_name, mail.to_addr))
    msg["Subject"] = mail.subject
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=domain)
    msg["X-Kobai-Case"] = mail.case_no
    if mail.kind:
        msg["X-Kobai-Kind"] = mail.kind
    if mail.in_reply_to:
        msg["In-Reply-To"] = mail.in_reply_to
        msg["References"] = mail.in_reply_to
    msg.set_content(mail.body)
    return msg


def _send_sync(settings: Settings, msg: EmailMessage) -> None:
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as s:
        s.send_message(msg)


# テストで差し替えるための口（送ったメールを覚えておく偽物に替える）
Sender = Callable[[Settings, EmailMessage], None]
_sender: Sender = _send_sync


def use_sender(sender: Sender) -> None:
    global _sender
    _sender = sender


async def send(settings: Settings, msg: EmailMessage) -> None:
    """送る。つながらなければ OSError（呼び出し側で「送れませんでした」にする）。"""
    await asyncio.to_thread(_sender, settings, msg)
