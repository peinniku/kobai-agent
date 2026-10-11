from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, func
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
