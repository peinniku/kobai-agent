"""仕入先シミュレータがメールで返した見積を、デモの原本（基準日の世界の原本）に結びつける。

シードした見積は「基準日の原本」をもとに記録済みの読み取り（domain/replays/）を引く。
シミュレータが返す見積も同じ生成器でデモの日付に写して作っているので、届いた原本が
「この案件・この仕入先の、いまのデモの日付での原本」と一字一句同じなら、同じ記録を引ける。
これで API キーのない公開デモでも、依頼 → 返信 → 読み取りが記録どおりに流れる。

一致しないもの（シミュレータで「手で返した」見積、手元で入れた原本など）は結びつけない。
"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.docgen import render
from app.models import AppMeta
from app.seed.dates import DateMapper


def _body(raw: bytes) -> str | None:
    m = message_from_bytes(raw, policy=policy.default)
    if not isinstance(m, EmailMessage):
        return None
    part = m.get_body(preferencelist=("plain",))
    if part is None:
        return None
    # 送るときに改行が CRLF になるので、比べる前にそろえる
    return str(part.get_content()).replace("\r\n", "\n").strip()


async def demo_fixture(
    db: AsyncSession, case_no: str, supplier_code: str | None, filename: str, data: bytes
) -> dict[str, Any] | None:
    """届いた原本がシミュレータの返した原本そのものなら、記録を引くための fixture を返す。"""
    if not supplier_code:
        return None
    from app.simulator.replies import case_of, quote_for, world

    cf = case_of(case_no)
    if cf is None:
        return None
    w = world()
    try:
        quote = quote_for(cf, w.supplier(supplier_code))
    except (KeyError, StopIteration, ValueError):
        return None
    meta = await db.get(AppMeta, "demo")
    if meta is None:
        return None
    anchor = date.fromisoformat(meta.value["anchor"])
    target = anchor + timedelta(days=int(meta.value.get("shift_days", 0)))
    shifted = render(w, cf, quote, DateMapper(anchor, target))
    same = hashlib.sha256(data).hexdigest() == shifted.sha256
    if not same and filename.endswith(".eml"):
        # 本文で見積が届いた：メール全体は送信のたびに変わる（日時・Message-ID）ので、本文で比べる
        body = _body(data)
        same = body is not None and body == _body(shifted.content)
    if not same:
        return None
    return {
        "quote": quote.id,
        "anchor_sha256": render(w, cf, quote).sha256,
        "anchor": anchor.isoformat(),
        "target": target.isoformat(),
        "substitutions": shifted.substitutions,
    }
