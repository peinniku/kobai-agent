"""ロールごとのホーム（docs/m6_operations.md §4）。

- GET /api/home/todos      購買担当：今日やること（確認待ちの見積・読めなかった照会の回答・差し戻し・回答期限切れ）
- GET /api/home/requests   依頼者：自部門の依頼の進み具合（段階と、いま何を待っているか）
- GET /api/home/decisions  決裁者：自分が最近した決裁
- GET /api/home/kpi        購買課長・管理者：購買課の状況（直近 30 日）
"""

from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from app.core import clock
from app.models import (
    Application,
    ApprovalStep,
    Case,
    CaseEvent,
    CaseQuote,
    Inquiry,
    Rfq,
    Supplier,
    User,
)
from app.modules.auth.deps import CurrentUser, Db
from app.modules.cases.evaluation import build_input, judge_date_for, safe_evaluate
from app.modules.cases.router import visible_cases

router = APIRouter(prefix="/api/home", tags=["home"])

TIER_TITLE = {"T1": "購買課長", "T2": "調達部長", "T3": "管理本部長", "T4": "取締役"}
OPEN = (
    "received",
    "collecting",
    "comparing",
    "inquiring",
    "drafting",
    "returned",
    "pending_approval",
)


def _short(name: str) -> str:
    for s in ("株式会社", "合同会社", "有限会社"):
        name = name.replace(s, "")
    return name.strip()


# ---- 購買担当：今日やること -----------------------------------------------------------


class TodoOut(BaseModel):
    kind: Literal["review", "unclear", "returned", "overdue"]
    case_no: str
    title: str
    text: str
    since: datetime | None


@router.get("/todos", response_model=list[TodoOut])
async def todos(db: Db, user: CurrentUser) -> list[TodoOut]:
    """自分が担当の案件で、自分が動かないと進まないもの（管理者は全件）。急ぐ順。"""
    cases = select(Case).where(Case.status.in_(OPEN))
    if user.role != "admin":
        cases = cases.where(Case.buyer_id == user.id)
    mine = {c.id: c for c in (await db.scalars(cases)).all()}
    if not mine:
        return []
    names = {s.code: _short(s.name) for s in (await db.scalars(select(Supplier))).all()}
    out: list[TodoOut] = []
    today = clock.today()

    for c in mine.values():
        if c.status == "returned":
            step = await db.scalar(
                select(ApprovalStep).join(Application, Application.id == ApprovalStep.application_id)
                .where(Application.case_id == c.id, ApprovalStep.result == "returned")
                .order_by(ApprovalStep.at.desc())
            )  # fmt: skip
            out.append(TodoOut(kind="returned", case_no=c.case_no, title=c.title,
                               text=f"差し戻されました：「{step.comment if step else ''}」",
                               since=step.at if step else None))  # fmt: skip

    reviews = (
        await db.scalars(
            select(CaseQuote).where(CaseQuote.case_id.in_(mine), CaseQuote.status == "review")
        )
    ).all()
    by_case: dict[int, list[CaseQuote]] = {}
    for q in reviews:
        by_case.setdefault(q.case_id, []).append(q)
    for cid, qs in by_case.items():
        who = "・".join(names.get(q.supplier_code or "", "") for q in qs if q.supplier_code)
        out.append(TodoOut(kind="review", case_no=mine[cid].case_no, title=mine[cid].title,
                           text=f"届いた見積 {len(qs)} 件の確認" + (f"（{who}）" if who else ""),
                           since=min(q.received_at for q in qs)))  # fmt: skip

    for inq in (
        await db.scalars(
            select(Inquiry).where(Inquiry.case_id.in_(mine), Inquiry.status == "unclear")
        )
    ).all():
        c = mine[inq.case_id]
        out.append(TodoOut(kind="unclear", case_no=c.case_no, title=c.title,
                           text=f"{names.get(inq.supplier_code, '')}の照会の回答を確かめる（自動で読めませんでした）",
                           since=inq.answered_at))  # fmt: skip

    late = (
        await db.scalars(
            select(Rfq).where(Rfq.case_id.in_(mine), Rfq.answered_at.is_(None),
                              Rfq.declined.is_(False), Rfq.due_on < today)
        )
    ).all()  # fmt: skip
    late_by: dict[int, list[Rfq]] = {}
    for r in late:
        late_by.setdefault(r.case_id, []).append(r)
    for cid, rs in late_by.items():
        c = mine[cid]
        who = "・".join(names.get(r.supplier_code, "") for r in rs)
        due = min(r.due_on for r in rs)
        out.append(TodoOut(kind="overdue", case_no=c.case_no, title=c.title,
                           text=f"回答期限（{due.month}/{due.day}）を過ぎた依頼：{who}",
                           since=None))  # fmt: skip

    order = {"returned": 0, "review": 1, "unclear": 2, "overdue": 3}
    return sorted(
        out, key=lambda t: (order[t.kind], t.since.timestamp() if t.since else float("inf"))
    )


# ---- 依頼者：自部門の依頼 ------------------------------------------------------------------


class RequestOut(BaseModel):
    case_no: str
    title: str
    status: str
    stage: int  # 1 見積依頼 / 2 比較・選定 / 3 申請書 / 4 決裁
    waiting_for: str
    desired_date: date
    approved_on: date | None


async def _waiting(db: Db, c: Case) -> tuple[int, str, date | None]:
    match c.status:
        case "received":
            return 1, "購買課が、見積を依頼する仕入先を選んでいます", None
        case "collecting":
            rfqs = (await db.scalars(select(Rfq).where(Rfq.case_id == c.id))).all()
            got = sum(1 for r in rfqs if r.answered_at)
            return 1, f"仕入先の見積を待っています（回答 {got}/{len(rfqs)} 社）", None
        case "comparing":
            return 2, "購買課が見積を比べています", None
        case "inquiring":
            return 2, "購買課が、見積の足りない点を仕入先に確かめています", None
        case "drafting":
            return 3, "購買課が申請書を作っています", None
        case "returned":
            return 3, "差し戻された申請書を、購買課が直しています", None
        case "pending_approval":
            app = await db.scalar(select(Application).where(Application.case_id == c.id))
            tier = app.route[app.step]["tier"] if app and app.step < len(app.route) else ""
            return 4, f"{TIER_TITLE.get(tier, '決裁者')}の承認を待っています", None
        case "approved":
            on = await judge_date_for(db, c)
            return 4, "承認されました", on
        case _:
            return 1, "", None


@router.get("/requests", response_model=list[RequestOut])
async def requests(db: Db, user: CurrentUser) -> list[RequestOut]:
    """見られる案件のうち、進行中と直近 30 日に承認されたもの（依頼者は自部門だけ）。"""
    since = clock.today() - timedelta(days=30)
    out = []
    for c in (await db.scalars(visible_cases(user).order_by(Case.desired_date))).unique():
        if c.status not in (*OPEN, "approved"):
            continue
        stage, text, on = await _waiting(db, c)
        if c.status == "approved" and (on is None or on < since):
            continue
        out.append(RequestOut(case_no=c.case_no, title=c.title, status=c.status, stage=stage,
                              waiting_for=text, desired_date=c.desired_date, approved_on=on))  # fmt: skip
    # 進行中を先に、承認済みは新しい順に後ろへ
    return sorted(
        out, key=lambda r: (r.status == "approved", -(r.approved_on or date.min).toordinal())
    )


# ---- 決裁者：自分の最近の決裁 ---------------------------------------------------------------


class DecisionOut(BaseModel):
    case_no: str
    title: str
    result: str  # approved / returned
    tier: str
    at: datetime
    amount: int | None
    comment: str | None


@router.get("/decisions", response_model=list[DecisionOut])
async def decisions(db: Db, user: CurrentUser) -> list[DecisionOut]:
    rows = (
        await db.execute(
            select(ApprovalStep, Case, CaseEvent.data)
            .join(Application, Application.id == ApprovalStep.application_id)
            .join(Case, Case.id == Application.case_id)
            .outerjoin(CaseEvent, (CaseEvent.case_id == Case.id) & (CaseEvent.type == "approval.approved"))
            .where(ApprovalStep.approver_id == user.id)
            .order_by(ApprovalStep.at.desc()).limit(8)
        )
    ).all()  # fmt: skip
    return [
        DecisionOut(case_no=c.case_no, title=c.title, result=s.result, tier=s.tier, at=s.at,
                    amount=int(data["amount"]) if data and "amount" in data else None, comment=s.comment)
        for s, c, data in rows
    ]  # fmt: skip


# ---- 購買課の状況（購買課長・管理者） ------------------------------------------------------


class KpiOut(BaseModel):
    days: int
    approved: int
    approved_amount: int
    lead_days_median: float | None  # 受付から承認までの日数（中央値）
    returned_rate: float | None  # 提出した案件のうち、差し戻しがあった割合
    stopped_quotes: int  # 規程で選定の対象から外れた見積
    stopped_by: dict[str, int]  # 条文の見出し → 件数
    prev: dict[str, float | int | None]  # その前の 30 日（比較用）


def _may_see_kpi(user: User) -> bool:
    return user.role == "admin" or (user.role == "approver" and user.department_code == "D-PU")


HARD = {"R-B1": "取引停止・品類外", "R-B7": "有効期限切れ", "R-B8": "必須条件を満たさない",
        "R-A5": "予算超過", "R-B2": "仕入先評価の基準未満", "R-B3": "納期に間に合わない"}  # fmt: skip


async def _window(db: Db, start: date, end: date) -> dict[str, float | int | None]:
    def in_window(at: datetime) -> bool:
        d = at.astimezone(clock.TOKYO).date()
        return start <= d < end

    approved = [
        (e, c)
        for e, c in (
            await db.execute(
                select(CaseEvent, Case).join(Case, Case.id == CaseEvent.case_id)
                .where(CaseEvent.type == "approval.approved")
            )
        ).all()
        if in_window(e.at)
    ]  # fmt: skip
    leads = [(e.at.astimezone(clock.TOKYO).date() - c.created_on).days for e, c in approved]
    submitted = {
        e.case_id
        for e in (
            await db.scalars(select(CaseEvent).where(CaseEvent.type == "application.submitted"))
        ).all()
        if in_window(e.at)
    }
    returned = {
        e.case_id
        for e in (
            await db.scalars(select(CaseEvent).where(CaseEvent.type == "approval.returned"))
        ).all()
        if in_window(e.at)
    }
    return {
        "approved": len(approved),
        "approved_amount": sum(int(e.data.get("amount") or 0) for e, _ in approved),
        "lead_days_median": statistics.median(leads) if leads else None,
        "returned_rate": round(len(returned & submitted) / len(submitted), 3)
        if submitted
        else None,
    }


@router.get("/kpi", response_model=KpiOut)
async def kpi(db: Db, user: CurrentUser) -> KpiOut:
    if not _may_see_kpi(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "購買課長と管理者だけが見られます")
    today = clock.today()
    days = 30
    now_w = await _window(db, today - timedelta(days=days - 1), today + timedelta(days=1))
    prev_w = await _window(
        db, today - timedelta(days=2 * days - 1), today - timedelta(days=days - 1)
    )
    # 規程で止めた見積：この期間に受け付けた案件の見積のうち、選定の対象から外れたもの
    stopped: dict[str, int] = {}
    since = today - timedelta(days=days - 1)
    for c in (await db.scalars(select(Case).where(Case.created_on >= since))).all():
        ci, _ = await build_input(db, c)
        ev = safe_evaluate(ci, await judge_date_for(db, c) if c.status == "approved" else today)
        for q in ev.quotes.values():
            fails = [r for r, f in q.findings.items() if f.result == "fail" and r in HARD]
            if fails:
                label = HARD[fails[0]]
                stopped[label] = stopped.get(label, 0) + 1
    return KpiOut(
        days=days,
        approved=int(now_w["approved"] or 0),
        approved_amount=int(now_w["approved_amount"] or 0),
        lead_days_median=now_w["lead_days_median"],  # type: ignore[arg-type]
        returned_rate=now_w["returned_rate"],  # type: ignore[arg-type]
        stopped_quotes=sum(stopped.values()),
        stopped_by=dict(sorted(stopped.items(), key=lambda kv: -kv[1])),
        prev=prev_w,
    )
