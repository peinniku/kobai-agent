"""Mailpit の API（受信側）。新着の知らせ（Webhook）で ID を受け取り、原文を取りに行く。

- GET /api/v1/messages … 一覧（「今すぐ受信」の取り直し用）
- GET /api/v1/message/{ID}/raw … 原文（.eml）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings


@dataclass
class Summary:
    id: str  # Mailpit の ID
    message_id: str  # メールの Message-ID
    from_addr: str


def summary_of(item: dict[str, Any]) -> Summary:
    """一覧の 1 件、または Webhook の本文から、要るところだけ取り出す。"""
    frm = item.get("From") or {}
    return Summary(
        id=str(item.get("ID", "")),
        message_id=str(item.get("MessageID", "")),
        from_addr=str(frm.get("Address", "") if isinstance(frm, dict) else frm),
    )


class Mailpit:
    def __init__(self, settings: Settings) -> None:
        self._base = settings.mailpit_url.rstrip("/")

    async def recent(self, limit: int = 100) -> list[Summary]:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{self._base}/api/v1/messages", params={"limit": limit})
            r.raise_for_status()
            return [summary_of(m) for m in r.json().get("messages", [])]

    async def raw(self, mailpit_id: str) -> bytes:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(f"{self._base}/api/v1/message/{mailpit_id}/raw")
            r.raise_for_status()
            return r.content
