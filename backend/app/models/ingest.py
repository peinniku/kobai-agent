from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class QuoteDocument(Base):
    """見積の原本（docs/m3_ingest.md §7）。ファイルそのものは STORAGE_DIR に置く。"""

    __tablename__ = "quote_document"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_case.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str]
    media_type: Mapped[str] = mapped_column(String(128))
    format: Mapped[str | None] = mapped_column(String(16))  # 判定した形式（読めなければ None）
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_path: Mapped[str]
    source: Mapped[str] = mapped_column(String(16))  # upload / mail / seed
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # デモの原本：基準日の原本のハッシュ（記録済みの応答を引く鍵）と、日付の置き換え表
    fixture: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class QuoteExtraction(Base):
    """原本 1 通の読み取り。下書き（QuoteDraft の JSON）は、人が直すとここが更新される。"""

    __tablename__ = "quote_extraction"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("quote_document.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(16))  # reading / review / confirmed / failed
    error: Mapped[str | None]
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    edits: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    provider: Mapped[str | None] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(64))
    model_version: Mapped[str | None] = mapped_column(String(96))
    prompt_version: Mapped[str | None] = mapped_column(String(16))
    escalated: Mapped[bool] = mapped_column(default=False)
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_jpy: Mapped[float | None] = mapped_column(Numeric(12, 4))
    latency_ms: Mapped[int] = mapped_column(default=0)
    source: Mapped[str | None] = mapped_column(
        String(16)
    )  # live / cache / replay / oracle / manual
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
