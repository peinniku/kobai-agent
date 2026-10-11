"""状態是正（docs/m6_operations.md §5.2）：止まった案件を管理者が直す、限られた操作だけ。

状態を自由に書き換える操作は作らない。どれも理由が必須で、出来事（admin.*）として残り、担当に知らせる。
いまの状態で使える操作だけを options() が返す（画面はそれだけを出す）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import now
from app.mail.inquiry import _settle  # pyright: ignore[reportPrivateUsage]
from app.models import (
    Application,
    Case,
    CaseEvent,
    CaseLock,
    CaseQuote,
    Inquiry,
    QuoteDocument,
    Rfq,
    Supplier,
    User,
)

STATUS = {"pending_approval": "承認待ち", "drafting": "申請書作成中", "inquiring": "仕入先照会中",
          "comparing": "確認・比較中"}  # fmt: skip


class CorrectionError(Exception):
    pass


@dataclass
class Option:
    action: str  # unlock / reread / close_rfq / close_inquiry / back / reassign
    target: str | None  # 見積の鍵・依頼や照会の ID・新しい担当のログイン
    label: str  # 画面に出す 1 文（何をするか）
    effect: str  # 押すと何が起きるか


def _short(name: str) -> str:
    for s in ("株式会社", "合同会社", "有限会社"):
        name = name.replace(s, "")
    return name.strip()


async def options(db: AsyncSession, case: Case) -> list[Option]:
    out: list[Option] = []
    names = {s.code: _short(s.name) for s in (await db.scalars(select(Supplier))).all()}

    lock = await db.get(CaseLock, case.id)
    if lock is not None:
        holder = await db.get(User, lock.user_id)
        out.append(Option("unlock", None, f"申請書の占有を外す（{holder.name if holder else '不明'}が編集中）",
                          "担当者が編集を続けていた場合、保存していない変更は失われます"))  # fmt: skip

    for q in (
        await db.scalars(
            select(CaseQuote).where(CaseQuote.case_id == case.id, CaseQuote.status.in_(("reading", "review")),
                                    CaseQuote.document_id.is_not(None))
        )
    ).all():  # fmt: skip
        who = names.get(q.supplier_code or "", "") or q.key
        state = "読み取り中のまま" if q.status == "reading" else "確認待ち"
        out.append(Option("reread", q.key, f"{who}の見積をもう一度読み取る（{state}）",
                          "読み取った値と人の修正を捨てて、原本から読み直します"))  # fmt: skip

    for r in (
        await db.scalars(
            select(Rfq).where(
                Rfq.case_id == case.id, Rfq.answered_at.is_(None), Rfq.declined.is_(False)
            )
        )
    ).all():
        out.append(Option("close_rfq", str(r.id), f"{names.get(r.supplier_code, '')}への見積依頼を閉じる",
                          "回答を待つのをやめます（届いた見積は、閉じた後でも取り込めます）"))  # fmt: skip
    for i in (
        await db.scalars(
            select(Inquiry).where(Inquiry.case_id == case.id, Inquiry.status == "sent")
        )
    ).all():
        out.append(Option("close_inquiry", str(i.id), f"{names.get(i.supplier_code, '')}への照会を閉じる",
                          "回答を待つのをやめます。足りない項目は、見積の値を直すか照会し直します"))  # fmt: skip

    if case.status == "pending_approval":
        out.append(Option("back", "drafting", "承認待ちから申請書作成中へ戻す",
                          "決裁の流れを止め、担当が直して出し直せるようにします。済んだ決裁の記録は残ります"))  # fmt: skip

    buyers = (
        await db.scalars(select(User).where(User.role == "buyer", User.is_active.is_(True)))
    ).all()
    for b in buyers:
        if b.id != case.buyer_id:
            out.append(Option("reassign", b.login, f"担当を{b.name}に替える",
                              "以後の通知と「今日やること」は新しい担当に届きます"))  # fmt: skip
    return out


async def apply(
    db: AsyncSession, case: Case, admin: User, action: str, target: str | None, reason: str
) -> tuple[Option, list[str]]:
    """是正を 1 つ行う。戻り値は（行った操作, 裏で読み取りにかける見積の鍵）。"""
    if not reason.strip():
        raise CorrectionError("理由を書いてください")
    opt = next(
        (o for o in await options(db, case) if o.action == action and o.target == target), None
    )
    if opt is None:
        raise CorrectionError("いまの案件の状態では、この操作はできません")
    reread: list[str] = []
    data: dict[str, Any] = {
        "action": action,
        "target": target,
        "label": opt.label,
        "reason": reason.strip(),
    }

    match action:
        case "unlock":
            await db.execute(delete(CaseLock).where(CaseLock.case_id == case.id))
        case "reread":
            q = await db.scalar(
                select(CaseQuote).where(CaseQuote.case_id == case.id, CaseQuote.key == target)
            )
            assert q is not None and q.document_id is not None
            doc = await db.get(QuoteDocument, q.document_id)
            assert doc is not None
            q.status, q.data = "reading", None
            reread.append(q.key)
        case "close_rfq":
            r = await db.get(Rfq, int(target or 0))
            assert r is not None
            r.declined, r.answered_at = True, now()
            open_ = await db.scalar(
                select(Rfq.id).where(
                    Rfq.case_id == case.id, Rfq.answered_at.is_(None), Rfq.declined.is_(False)
                )
            )
            has_quotes = await db.scalar(
                select(CaseQuote.id).where(
                    CaseQuote.case_id == case.id, CaseQuote.status != "cancelled"
                )
            )
            if open_ is None and case.status == "collecting" and has_quotes:
                case.status = "comparing"
        case "close_inquiry":
            i = await db.get(Inquiry, int(target or 0))
            assert i is not None
            i.status = "closed"
            await _settle(db, case)
        case "back":
            app = await db.scalar(select(Application).where(Application.case_id == case.id))
            if app is not None:
                app.status, app.step = "drafting", 0
            case.status = "drafting"
        case "reassign":
            new = await db.scalar(select(User).where(User.login == target))
            assert new is not None
            data["from"] = case.buyer_id
            case.buyer_id = new.id
        case _:
            raise CorrectionError("知らない操作です")
    db.add(CaseEvent(case_id=case.id, actor_id=admin.id, type=f"admin.{action}", data=data))
    await db.flush()
    return opt, reread
