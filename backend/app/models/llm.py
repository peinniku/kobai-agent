from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Numeric, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class LlmCall(Base):
    """LLM の呼び出しの記録とキャッシュ（docs/m3_ingest.md §6.3）。

    同じ鍵の呼び出しはここから返し、費用はかからない。1 日の上限額もここで数える。
    """

    __tablename__ = "llm_call"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    task: Mapped[str] = mapped_column(String(32), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(64))
    model_version: Mapped[str | None] = mapped_column(String(96))
    prompt_version: Mapped[str] = mapped_column(String(16))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    latency_ms: Mapped[int]
    cost_jpy: Mapped[float | None] = mapped_column(Numeric(12, 4))
    response: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
