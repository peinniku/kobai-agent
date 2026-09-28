"""メールのデモを最初からやり直す（見積依頼・照会・受信と、それで届いた見積を消す）。

  uv run python -m app.seed.reset_mail

- 照会の回答で補った値は元に戻す
- メールで届いた見積（原本の出所が mail）を消す
- 見積依頼・照会・メールの記録と経過を消し、案件の状態を基準案件の状態に戻す
- Mailpit の受信箱と、仕入先シミュレータの記録も消す（動いていなければ飛ばす）
ほかのデータ（申請書・決裁・人の選択）には触れない。
"""

from __future__ import annotations

import asyncio
import contextlib

import httpx
from sqlalchemy import delete, or_, select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.domain.loader import load_world
from app.mail import inquiry
from app.models import (
    Case,
    CaseEvent,
    CaseQuote,
    Inquiry,
    MailMessage,
    QuoteDocument,
    Rfq,
    User,
)


async def reset() -> list[str]:
    world = load_world(get_settings().domain_dir)
    touched = []
    async with get_sessionmaker()() as db:
        admin = await db.scalar(select(User).where(User.role == "admin"))
        assert admin is not None
        for inq in (await db.scalars(select(Inquiry).where(Inquiry.status == "applied"))).all():
            case = await db.get(Case, inq.case_id)
            assert case is not None
            await inquiry.undo(db, case, inq, user=admin)
        case_ids = set((await db.scalars(select(MailMessage.case_id))).all()) - {None}
        docs = (await db.scalars(select(QuoteDocument).where(QuoteDocument.source == "mail"))).all()
        case_ids |= {d.case_id for d in docs}
        for d in docs:
            await db.execute(delete(CaseQuote).where(CaseQuote.document_id == d.id))
            await db.delete(d)
        await db.execute(delete(Inquiry))
        await db.execute(delete(Rfq))
        await db.execute(delete(MailMessage))
        await db.execute(
            delete(CaseEvent).where(
                CaseEvent.case_id.in_(case_ids),
                or_(
                    CaseEvent.type.like("rfq.%"),
                    CaseEvent.type.like("mail.%"),
                    CaseEvent.type.like("inquiry.%"),
                    CaseEvent.type.like("quote.%"),
                ),
            )
        )
        await db.flush()
        status = {c.case_no: c.status for c in world.cases}
        for cid in case_ids:
            case = await db.get(Case, cid)
            if case is None:
                continue
            if case.case_no in status and case.status in ("collecting", "comparing", "inquiring"):
                case.status = status[case.case_no]
            touched.append(case.case_no)
        # 照会の回答で補ったが取り消していない案件も、状態を基準に戻す
        for c in (await db.scalars(select(Case).where(Case.status == "inquiring"))).all():
            c.status = status.get(c.case_no, "comparing")
        await db.commit()
    settings = get_settings()
    async with httpx.AsyncClient(timeout=5) as c:
        for method, url in (("DELETE", f"{settings.mailpit_url}/api/v1/messages"),
                            ("POST", f"{settings.sim_url}/sim/api/reset")):  # fmt: skip
            with contextlib.suppress(httpx.HTTPError):
                await c.request(method, url)
    return sorted(touched)


def main() -> None:
    cases = asyncio.run(reset())
    print("メールのデモをやり直せる状態にしました" + (f"（{', '.join(cases)}）" if cases else ""))


if __name__ == "__main__":
    main()
