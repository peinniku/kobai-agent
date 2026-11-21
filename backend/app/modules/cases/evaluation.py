"""案件の判定：DB の事実から判定エンジンの入力を組み立て、結果を画面向けに返す。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.domain.rules import (
    RULES,
    CaseEvaluation,
    CaseInput,
    Finding,
    QuoteEvaluation,
    RelatedCase,
    SupplierFacts,
    evaluate,
)
from app.domain.schema import ApprovalTier as TierSpec
from app.domain.schema import PurchaseRequest, Quote
from app.models import ApprovalTier, Case, CaseEvent, CaseQuote, Supplier, User
from app.modules.auth.deps import CurrentUser, Db
from app.modules.cases.router import visible_cases
from app.modules.masters.router import latest_evaluations

router = APIRouter(prefix="/api/cases", tags=["cases"])

FORMAT_LABEL = {
    "xlsx": "Excel",
    "pdf": "PDF",
    "scan_jpg": "スキャン画像",
    "scan_pdf": "スキャン PDF",
    "csv_sjis": "CSV",
    "mail_body": "メール本文",
    "mail_body_en": "メール本文（英語）",
    "docx": "Word",
    "html": "Web 見積",
}

ResultT = Literal["pass", "warn", "fail", "missing", "out_of_scope", "na"]


class RuleOut(BaseModel):
    id: str
    article: str
    title: str
    level: Literal["case", "quote"]


class FindingOut(BaseModel):
    rule_id: str
    article: str
    title: str
    result: ResultT
    message: str


class SupplierBrief(BaseModel):
    code: str
    name: str
    rank: str
    on_time_rate: int
    status: str


class LineOut(BaseModel):
    description: str
    unit_price: int
    quantity: int
    amount: int


class OptionOut(BaseModel):
    id: str
    name: str
    unit_price: int
    quantity: int
    required_for: str | None  # 必須条件を満たすために加算したなら、その条件
    selected: bool = False  # 任意オプションを人が付けたか


class CostItemOut(BaseModel):
    label: str
    amount: int | None


class InquiredOut(BaseModel):
    """照会の回答で補った項目（出所：照会回答のメール）。"""

    path: str  # delivery / shipping / valid_until / requirements.<id>
    quote: str  # 回答の本文からの引用
    supplier: str  # 回答した会社
    at: str
    inquiry: int
    mail: int


class QuoteEvalOut(BaseModel):
    id: str
    supplier: SupplierBrief
    format: str
    format_label: str
    channel: str
    quote_no: str
    issued_on: date
    valid_until: date | None
    delivery_kind: str
    lines: list[LineOut]
    options: list[OptionOut]
    headline: int
    order_quantity: int
    breakdown: list[CostItemOut]
    total: int | None
    total_lower_bound: int
    arrival: date | None
    missing_fields: list[str]
    eligible: bool
    selectable: bool  # 発注先に選べるか（規程を満たす、または理由を付けて上書きできる不適合だけ）
    chosen: bool  # いまの発注先（人が選んだ見積、未選択なら推薦）
    # 推薦 / 候補 / 理由が要る（第 10 条・第 11 条の不適合。理由を書けば選べる）/ 除外（選べない）/ 情報待ち（照会で候補に戻りうる）
    status: Literal["recommended", "candidate", "needs_reason", "excluded", "waiting"]
    findings: list[FindingOut]
    inquired: list[InquiredOut] = []


class RecommendationOut(BaseModel):
    quote_id: str | None
    total: int | None
    hold: bool
    out_of_scope: bool
    reason: str
    priority: Literal["cost", "delivery"]
    cheapest_quote_id: str | None
    premium: int


class AggregationOut(BaseModel):
    case_nos: list[str]
    combined_total: int


class RequiredReasonOut(BaseModel):
    code: str
    article: str
    label: str


class RouteStepOut(BaseModel):
    tier: str
    title: str | None
    approver_name: str | None


class CaseEvaluationOut(BaseModel):
    judge_date: date
    rules: list[RuleOut]
    budget_amount: int
    desired_date: date
    quantity: int
    unit: str
    quotes: list[QuoteEvalOut]
    case_findings: list[FindingOut]
    recommendation: RecommendationOut
    decision_amount: int | None
    tier: str | None
    tier_title: str | None
    approver_name: str | None
    aggregation: AggregationOut | None
    headline_cheapest: str | None
    selected: str | None  # 人が選んだ見積（未選択なら None）
    chosen: str | None  # 申請の対象（選んだ見積、なければ推薦）
    required_reasons: list[RequiredReasonOut]
    approval_route: list[RouteStepOut]


def _finding(f: Finding) -> FindingOut:
    return FindingOut(
        rule_id=f.rule_id, article=f.article, title=f.title, result=f.result, message=f.message
    )


def purchase_request(case: Case) -> PurchaseRequest:
    """DB の案件から、判定と抽出が使う依頼書の型を作る。"""
    return PurchaseRequest(
        product=case.product_code, category=case.category_code, quantity=case.quantity, unit=case.unit,
        desired_date=case.desired_date, delivery_location=case.delivery_location,
        budget_account=case.budget_account, budget_amount=case.budget_amount,
        estimated_unit_price=case.estimated_unit_price,
        requirements=[{"id": r.key, "text": r.text} for r in case.requirements],  # type: ignore[misc]
        priorities=case.priorities, note=case.note,
    )  # fmt: skip


async def build_input(
    db: AsyncSession, case: Case, override: dict[str, Quote] | None = None
) -> tuple[CaseInput, dict[str, CaseQuote]]:
    """判定の入力。override を渡すと、その見積を加えて（同じ鍵なら置き換えて）判定する
    （確認画面で、直した値がどう効くかを確定の前に見せるため）。"""
    rows = (
        await db.scalars(
            select(CaseQuote)
            .where(CaseQuote.case_id == case.id, CaseQuote.status == "active")
            .order_by(CaseQuote.id)
        )
    ).all()
    evals = await latest_evaluations(db)
    suppliers = (await db.scalars(select(Supplier))).all()
    facts = {
        s.code: SupplierFacts(
            code=s.code, name=s.name, status=s.status,  # type: ignore[arg-type]
            categories=frozenset(c.code for c in s.categories), rank=s.rank,  # type: ignore[arg-type]
            on_time_rate=evals[s.code].on_time_rate if s.code in evals else 0,
        )
        for s in suppliers
    }  # fmt: skip
    tiers = [
        TierSpec(tier=t.tier, min=t.min_amount, max=t.max_amount, title=t.title)  # type: ignore[arg-type]
        for t in (await db.scalars(select(ApprovalTier).order_by(ApprovalTier.tier))).all()
    ]
    # 分割発注の合算相手：同一部門・同一品類で決裁済みの案件（決裁額）
    approved = (
        await db.execute(
            select(Case, CaseEvent.data)
            .join(CaseEvent, CaseEvent.case_id == Case.id)
            .where(
                CaseEvent.type == "approval.approved",
                Case.department_code == case.department_code,
                Case.category_code == case.category_code,
                Case.id != case.id,
            )
        )
    ).all()
    related = [
        RelatedCase(case_no=c.case_no, department=c.department_code, category=c.category_code,
                    created_on=c.created_on, amount=int(data["amount"]))
        for c, data in approved
    ]  # fmt: skip
    request = purchase_request(case)
    quotes = [Quote.model_validate({**r.data, "id": r.key}) for r in rows if r.data is not None]
    if override:
        quotes = [q for q in quotes if q.id not in override] + list(override.values())
    keys = {q.id for q in quotes}
    return (
        CaseInput(
            case_no=case.case_no, department=case.department_code, created_on=case.created_on,
            request=request, quotes=quotes, suppliers=facts,
            standard_unit_price=case.product.standard_unit_price, approval_tiers=tiers,
            related_cases=related,
            # 人の選択（取り消した見積を選んでいたら、選択はなかったことにする）
            selected=case.selected_quote_key if case.selected_quote_key in keys else None,
            optional={k: frozenset(v) for k, v in (case.optional_options or {}).items() if k in keys},
        ),
        {r.key: r for r in rows},
    )  # fmt: skip


def _status(
    qid: str, e: QuoteEvaluation, ev: CaseEvaluation
) -> Literal["recommended", "candidate", "needs_reason", "excluded", "waiting"]:
    if qid == ev.recommendation.quote_id:
        return "recommended"
    if e.eligible:
        return "candidate"
    if e.selectable:
        return "needs_reason"
    return "waiting" if e.blocked_only_by_missing else "excluded"


def to_out(
    c: CaseInput, ev: CaseEvaluation, tier_rows: dict[str, tuple[str, str]]
) -> CaseEvaluationOut:
    req_text = {r.id: r.text for r in c.request.requirements}
    quotes = []
    for q in c.quotes:
        e = ev.quotes.get(q.id)
        if e is None:
            continue
        sup = c.suppliers[q.supplier]
        required = {
            v.removeprefix("option:"): k
            for k, v in q.requirements.items()
            if v.startswith("option:")
        }
        quotes.append(
            QuoteEvalOut(
                id=q.id,
                supplier=SupplierBrief(
                    code=sup.code,
                    name=sup.name,
                    rank=sup.rank,
                    on_time_rate=sup.on_time_rate,
                    status=sup.status,
                ),
                format=q.format,
                format_label=FORMAT_LABEL.get(q.format, q.format),
                channel=q.channel,
                quote_no=q.quote_no,
                issued_on=q.issued_on,
                valid_until=q.valid_until,
                delivery_kind=q.delivery.kind,
                lines=[LineOut(**line.model_dump()) for line in q.lines],
                options=[
                    OptionOut(
                        id=o.id,
                        name=o.name,
                        unit_price=o.unit_price,
                        quantity=o.quantity,
                        required_for=req_text.get(required[o.id]) if o.id in required else None,
                        selected=o.id in c.optional.get(q.id, frozenset()),
                    )
                    for o in q.options
                ],
                headline=e.headline,
                order_quantity=e.order_quantity,
                breakdown=[CostItemOut(label=i.label, amount=i.amount) for i in e.breakdown],
                total=e.total,
                total_lower_bound=e.total_lower_bound,
                arrival=e.arrival,
                missing_fields=e.missing_fields,
                eligible=e.eligible,
                selectable=e.selectable,
                chosen=q.id == ev.chosen,
                status=_status(q.id, e, ev),
                findings=[_finding(f) for f in e.findings.values()],
            )
        )
    tier_title, approver = tier_rows.get(ev.tier or "", (None, None))
    r = ev.recommendation
    return CaseEvaluationOut(
        judge_date=ev.judge_date,
        rules=[RuleOut(id=x.id, article=x.article, title=x.title, level=x.level) for x in RULES],
        budget_amount=c.request.budget_amount, desired_date=c.request.desired_date,
        quantity=c.request.quantity, unit=c.request.unit,
        quotes=quotes,
        case_findings=[_finding(f) for f in ev.case_findings.values()],
        recommendation=RecommendationOut(quote_id=r.quote_id, total=r.total, hold=r.hold,
                                         out_of_scope=r.out_of_scope, reason=r.reason, priority=r.priority,
                                         cheapest_quote_id=r.cheapest_quote_id, premium=r.premium),
        decision_amount=ev.decision_amount, tier=ev.tier, tier_title=tier_title, approver_name=approver,
        aggregation=AggregationOut(case_nos=ev.aggregation[0], combined_total=ev.aggregation[1])
        if ev.aggregation else None,
        headline_cheapest=ev.headline_cheapest,
        selected=c.selected, chosen=ev.chosen,
        required_reasons=[RequiredReasonOut(code=x.code, article=x.article, label=x.label)
                          for x in ev.required_reasons],
        approval_route=[RouteStepOut(tier=t, title=tier_rows.get(t, (None, None))[0],
                                     approver_name=tier_rows.get(t, (None, None))[1])
                        for t in ev.approval_route],
    )  # fmt: skip


def safe_evaluate(c: CaseInput, judge_date: date) -> CaseEvaluation:
    """選んだ見積が（事実が変わって）選べなくなっていたら、選択なしで判定する。"""
    try:
        return evaluate(c, judge_date)
    except ValueError:
        return evaluate(replace(c, selected=None), judge_date)


async def judge_date_for(db: AsyncSession, case: Case) -> date:
    """決裁済みの案件は決裁した日、承認待ちの案件は提出した日の判定を見せる
    （その後の有効期限切れなどで、出した申請書と判定が食い違わないように）。それ以外は今日。"""
    kind = {"approved": "approval.approved", "pending_approval": "application.submitted"}.get(
        case.status
    )
    at = (
        await db.scalar(
            select(CaseEvent.at)
            .where(CaseEvent.case_id == case.id, CaseEvent.type == kind)
            .order_by(CaseEvent.at.desc())
            .limit(1)
        )
        if kind
        else None
    )
    return at.astimezone(clock.TOKYO).date() if at else clock.today()


async def evaluation_out(
    db: AsyncSession, case: Case, judge_date: date | None = None
) -> CaseEvaluationOut:
    """画面に出す判定（判定日を省くと、決裁済みは決裁した日・それ以外は今日）。"""
    c, rows = await build_input(db, case)
    ev = safe_evaluate(c, judge_date or await judge_date_for(db, case))
    tier_rows = {
        t.tier: (t.title, name)
        for t, name in (
            await db.execute(
                select(ApprovalTier, User.name).join(User, User.id == ApprovalTier.approver_id)
            )
        ).all()
    }
    out = to_out(c, ev, tier_rows)
    for qo in out.quotes:
        row = rows.get(qo.id)
        qo.inquired = [
            InquiredOut(path=path, quote=str(p.get("quote", "")), supplier=str(p.get("from", "")),
                        at=str(p.get("at", "")), inquiry=int(p["inquiry"]), mail=int(p["mail"]))
            for path, p in ((row.provenance or {}) if row else {}).items()
            if isinstance(p, dict) and p.get("origin") == "inquiry"
        ]  # fmt: skip
    return out


@router.get("/{case_no}/evaluation", response_model=CaseEvaluationOut)
async def case_evaluation(case_no: str, db: Db, user: CurrentUser) -> CaseEvaluationOut:
    case = await db.scalar(visible_cases(user).where(Case.case_no == case_no))
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    if case.status == "approved":
        # 決裁済みは、決裁した時点の判定を見せる（後でマスタを直しても変わらない）
        from app.models import Application

        snap = await db.scalar(select(Application.snapshot).where(Application.case_id == case.id))
        if snap:
            return CaseEvaluationOut.model_validate(snap)
    return await evaluation_out(db, case)


class CheckTally(BaseModel):
    passed: int
    warn: int
    fail: int
    missing: int


class CaseOverviewOut(BaseModel):
    case_no: str
    quotes: int
    recommended_supplier: str | None
    recommended_total: int | None
    hold: bool
    out_of_scope: bool
    reason: str
    tier: str | None
    tally: CheckTally
    # 推薦した見積と案件全体で「要確認」になった検査の名前（人が確かめること）
    attention: list[str]
    # 規程で選定の対象から外れた見積の数
    excluded: int


def _tally(ev: CaseEvaluation) -> CheckTally:
    results = [f.result for f in ev.case_findings.values()]
    for q in ev.quotes.values():
        results += [f.result for f in q.findings.values()]
    return CheckTally(
        passed=results.count("pass"),
        warn=results.count("warn"),
        fail=results.count("fail") + results.count("out_of_scope"),
        missing=results.count("missing"),
    )


@router.get("/-/overview", response_model=list[CaseOverviewOut])
async def cases_overview(db: Db, user: CurrentUser) -> list[CaseOverviewOut]:
    """一覧・ダッシュボード用：案件ごとの判定の要約。"""
    today = clock.today()
    out = []
    for case in (await db.scalars(visible_cases(user).order_by(Case.case_no))).unique():
        c, _ = await build_input(db, case)
        ev = safe_evaluate(
            c,
            await judge_date_for(db, case)
            if case.status in ("approved", "pending_approval")
            else today,
        )
        r = ev.recommendation
        out.append(
            CaseOverviewOut(
                case_no=case.case_no,
                quotes=len(c.quotes),
                recommended_supplier=c.suppliers[ev.quotes[r.quote_id].supplier].name
                if r.quote_id
                else None,
                recommended_total=r.total,
                hold=r.hold,
                out_of_scope=r.out_of_scope,
                reason=r.reason,
                tier=ev.tier,
                tally=_tally(ev),
                attention=[f.title for f in ev.case_findings.values() if f.result == "warn"]
                + (
                    [f.title for f in ev.quotes[r.quote_id].findings.values() if f.result == "warn"]
                    if r.quote_id
                    else []
                ),
                excluded=sum(
                    1
                    for q in ev.quotes.values()
                    if any(f.result == "fail" for f in q.findings.values())
                ),
            )
        )
    return out
