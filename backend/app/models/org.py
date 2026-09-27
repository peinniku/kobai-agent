from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamped


class Role(StrEnum):
    buyer = "buyer"
    approver = "approver"
    requester = "requester"
    admin = "admin"


class Department(Base):
    __tablename__ = "department"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str]
    parent: Mapped[str]


class User(Timestamped, Base):
    __tablename__ = "app_user"
    __table_args__ = (
        CheckConstraint("role in ('buyer','approver','requester','admin')", name="role"),
        CheckConstraint("(role = 'approver') = (tier is not null)", name="approver_has_tier"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str]
    kana: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    role: Mapped[str] = mapped_column(String(16))
    department_code: Mapped[str] = mapped_column(ForeignKey("department.code"))
    title: Mapped[str]
    tier: Mapped[str | None] = mapped_column(String(2))
    password_hash: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)

    department: Mapped[Department] = relationship(lazy="joined")


class AuthSession(Base):
    """ログインセッション。トークンそのものは保存せず、ハッシュだけを持つ。"""

    __tablename__ = "auth_session"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    user_agent: Mapped[str | None]

    user: Mapped[User] = relationship(lazy="joined")


class AppMeta(Base):
    """システム全体の設定値・シード情報（キーと JSON 値）。"""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB)  # type: ignore[type-arg]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
