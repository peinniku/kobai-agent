from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.purchasing import CaseEvent


class Notification(Base):
    """人あての通知（docs/m6_operations.md §3）。案件の出来事から、同じトランザクションで作る。

    案件に結びつかない通知（振り分け待ちのメール、LLM の上限額）は event_id・case_id が空。
    """

    __tablename__ = "notification"
    __table_args__ = (Index("ix_notification_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("case_event.id", ondelete="CASCADE"))
    case_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_case.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(48))  # 出来事の種類（quote.read など）
    text: Mapped[str]
    tone: Mapped[str] = mapped_column(String(8), default="info")  # info / action / done / warn
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    read_at: Mapped[datetime | None]

    event: Mapped[CaseEvent | None] = relationship(lazy="raise")


class WorkTime(Base):
    """担当者が案件の画面で操作していた時間（docs/m7_evaluation.md §5）。中身（入力した文字など）は持たない。

    工程：rfq（依頼の読解・見積依頼）／ read（見積の読取・確認）／ compare（比較・規程確認・決定）／ write（理由文）。
    同じ人・案件・工程・日の秒数を足していく。
    """

    __tablename__ = "work_time"
    __table_args__ = (UniqueConstraint("user_id", "case_id", "phase", "day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    case_id: Mapped[int] = mapped_column(ForeignKey("purchase_case.id", ondelete="CASCADE"))
    phase: Mapped[str] = mapped_column(String(16))
    day: Mapped[date]
    seconds: Mapped[int] = mapped_column(default=0)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
