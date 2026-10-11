from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MailMessage(Base):
    """送ったメールと受けたメール（docs/m5_mail.md §8）。原文（.eml）は STORAGE_DIR に置く。

    向き：out（送信）／ in（受信）。
    種類：rfq（見積依頼）・inquiry（照会）・quote（見積の返信）・answer（照会の回答）・other。
    状態：
      送信 … draft（下書き）→ sent（送信済み）／ failed
      受信 … unrouted（振り分け待ち）→ ingested（取り込み済み）／ noted（経過に残しただけ）／ ignored
    """

    __tablename__ = "mail_message"

    id: Mapped[int] = mapped_column(primary_key=True)
    direction: Mapped[str] = mapped_column(String(3))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    case_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_case.id", ondelete="CASCADE"), index=True
    )
    supplier_code: Mapped[str | None] = mapped_column(String(16))
    # 返信のもとになった送信メール（依頼・照会）
    reply_to_id: Mapped[int | None] = mapped_column(ForeignKey("mail_message.id"))
    from_addr: Mapped[str] = mapped_column(String(256))
    to_addr: Mapped[str] = mapped_column(String(256))
    subject: Mapped[str]
    body: Mapped[str]
    message_id: Mapped[str | None] = mapped_column(String(256), unique=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(256))
    references: Mapped[str | None]
    # 添付：[{"filename": "...", "size": 123, "quote": "Q-0541-01"}]
    attachments: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    raw_path: Mapped[str | None]  # 受信の原文（.eml）
    mailpit_id: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[datetime | None]  # 送信した／受信した日時


class Rfq(Base):
    """見積依頼（案件 × 仕入先、docs/m5_mail.md §3）。回答（見積の返信）が来たら answered_at を入れる。"""

    __tablename__ = "rfq"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_case.id", ondelete="CASCADE"), index=True
    )
    supplier_code: Mapped[str] = mapped_column(ForeignKey("supplier.code"))
    mail_id: Mapped[int] = mapped_column(ForeignKey("mail_message.id", ondelete="CASCADE"))
    sent_at: Mapped[datetime] = mapped_column(server_default=func.now())
    due_on: Mapped[date]
    answer_mail_id: Mapped[int | None] = mapped_column(ForeignKey("mail_message.id"))
    answered_at: Mapped[datetime | None]
    declined: Mapped[bool] = mapped_column(default=False)
    overdue_at: Mapped[datetime | None]  # 回答期限切れを知らせた時刻（同じ依頼は 1 回だけ）


class Inquiry(Base):
    """照会（docs/m5_mail.md §5）：見積 1 件について足りない項目を仕入先に尋ねる。

    種類：missing（記載のない項目、第 8 条 2 項）・requote（有効期限切れの再見積、第 8 条 3 項）・
    confirm（明細と金額の食い違いの確認、第 8 条 4 項）。
    状態：sent（回答待ち）→ applied（回答で補った）／ unclear（読めない・あいまい。人が確かめる）／
    undone（補った値を取り消した）／ answered（再見積・確認への返信を受けた）。
    result：{"answers": [...AI の読み], "applied": [{"path", "before", "after", "quote"}]}
    """

    __tablename__ = "inquiry"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_case.id", ondelete="CASCADE"), index=True
    )
    quote_key: Mapped[str] = mapped_column(String(24))
    supplier_code: Mapped[str] = mapped_column(ForeignKey("supplier.code"))
    kind: Mapped[str] = mapped_column(String(16))
    fields: Mapped[list[str]] = mapped_column(JSONB, default=list)
    mail_id: Mapped[int] = mapped_column(ForeignKey("mail_message.id", ondelete="CASCADE"))
    sent_at: Mapped[datetime] = mapped_column(server_default=func.now())
    status: Mapped[str] = mapped_column(String(16), default="sent")
    answer_mail_id: Mapped[int | None] = mapped_column(ForeignKey("mail_message.id"))
    answered_at: Mapped[datetime | None]
    result: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
