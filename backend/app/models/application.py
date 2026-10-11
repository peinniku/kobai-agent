from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Application(Base):
    """購買申請書（docs/m4_application.md §7）。案件ごとに 1 つ。

    状態：drafting（作成中）→ pending（承認待ち）→ approved（承認済み）／ returned（差し戻し）。
    提出した版（submitted_version_id）は固定し、決裁者はその版を見る。
    """

    __tablename__ = "application"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_case.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(16))
    quote_key: Mapped[str] = mapped_column(String(24))  # 選んだ見積
    submitted_version_id: Mapped[int | None]
    # 決裁ルート：[{"tier": "T1", "approver_id": 3}, ...]。提出の時点で確定する
    route: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    step: Mapped[int] = mapped_column(default=0)  # いま何段目か（0 から）
    # 決裁した時点の判定（CaseEvaluationOut）。決裁済みの案件はこれを見せる（マスタを直しても変わらない）
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ApplicationVersion(Base):
    """申請書の版。AI の下書き・AI の修正・人の編集のたびに 1 つ増える。"""

    __tablename__ = "application_version"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("application.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int]  # 1, 2, 3 …
    # 欄ごとの本文（引用の印 [[F3]] を含む）：{"selection_reason": "...", "non_selection": {...}, ...}
    body: Mapped[dict[str, Any]] = mapped_column(JSONB)
    author_kind: Mapped[str] = mapped_column(String(16))  # ai / human / template
    author_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    instruction: Mapped[str | None]  # この版を作った指示
    check: Mapped[dict[str, Any]] = mapped_column(JSONB)  # 検証（R-D1）の結果
    acknowledged: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )  # 人が根拠を確かめて解除した指摘
    facts_hash: Mapped[str] = mapped_column(String(64))  # 書いたときの事実の一覧
    model: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_jpy: Mapped[float | None] = mapped_column(Numeric(12, 4))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ApprovalStep(Base):
    """決裁の 1 段の結果（承認・差し戻し）。"""

    __tablename__ = "approval_step"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("application.id", ondelete="CASCADE"), index=True
    )
    version_id: Mapped[int] = mapped_column(ForeignKey("application_version.id"))
    step: Mapped[int]
    tier: Mapped[str] = mapped_column(String(4))
    approver_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    result: Mapped[str] = mapped_column(String(16))  # approved / returned
    comment: Mapped[str | None]
    # 差し戻しで指した箇所：[{"section": "non_selection", "quote": "..."}]
    targets: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class CaseLock(Base):
    """申請書の占有。期限を過ぎたら誰でも取れる。"""

    __tablename__ = "case_lock"

    case_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_case.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    expires_at: Mapped[datetime]


class UserPreset(Base):
    """人ごとの定番の指示（申請書の書き方）。"""

    __tablename__ = "user_preset"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True
    )
    instructions: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
