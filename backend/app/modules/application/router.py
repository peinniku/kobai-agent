"""申請書と決裁の API（docs/m4_application.md §8）。起草と修正は SSE で流す。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.application import agent, service
from app.application.facts import short_name
from app.application.verify import ApplicationBody, CheckIssue, CheckResult
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.ingest.service import load_case
from app.llm.service import DbCallStore, LLMService
from app.models import (
    Application,
    ApplicationVersion,
    ApprovalStep,
    ApprovalTier,
    Case,
    Supplier,
    User,
    UserPreset,
)
from app.modules.auth.deps import CurrentUser, Db
from app.modules.cases.router import visible_cases

router = APIRouter(prefix="/api", tags=["application"])


# ---- 入出力 -------------------------------------------------------------------------


class FactOut(BaseModel):
    id: str
    key: str
    text: str
    quote_id: str | None
    field: str | None


class ReasonOut(BaseModel):
    code: str
    article: str
    label: str
    needs_judgment: bool  # 事実だけでは書けない（担当者の判断が要る）


class VersionOut(BaseModel):
    number: int
    body: ApplicationBody
    author_kind: Literal["ai", "human", "template"]
    author_name: str | None
    instruction: str | None
    check: CheckResult
    acknowledged: list[dict[str, Any]]
    open_blocks: list[CheckIssue]
    stale: bool  # 書いた後に事実（見積・選択）が変わった
    model: str | None
    cost_jpy: float | None
    created_at: datetime


class VersionBrief(BaseModel):
    number: int
    author_kind: str
    author_name: str | None
    instruction: str | None
    created_at: datetime
    ok: bool


class RouteStepOut(BaseModel):
    tier: str
    title: str | None
    approver_name: str | None
    state: Literal["done", "current", "waiting", "returned"]
    comment: str | None
    at: datetime | None


class ReturnOut(BaseModel):
    comment: str
    targets: list[dict[str, Any]]
    by: str
    at: datetime


class SelectionOut(BaseModel):
    quote_id: str | None
    supplier_name: str | None
    total: int | None
    arrival: str | None
    breakdown: list[dict[str, Any]]
    decision_amount: int | None
    recommended: bool


class ApplicationOut(BaseModel):
    status: Literal["none", "drafting", "pending", "returned", "approved"]
    case_status: str
    selection: SelectionOut
    facts: list[FactOut]
    suppliers: dict[str, str]  # 見積 id → 社名
    required_reasons: list[ReasonOut]
    route: list[RouteStepOut]
    current: VersionOut | None
    submitted: VersionOut | None
    versions: list[VersionBrief]
    last_return: ReturnOut | None
    is_owner: bool = False  # 担当の購買担当（照会中などで今は直せなくても、書く人）
    can_edit: bool
    can_approve: bool
    lock_holder: str | None
    presets: list[str]
    ai_available: bool


class SelectionIn(BaseModel):
    quote: str | None
    optional: dict[str, list[str]] = {}


class DraftIn(BaseModel):
    instruction: str | None = None


class ReviseIn(BaseModel):
    instruction: str
    scope: dict[str, str] | None = None  # {"section": "...", "text": "..."}


class VersionIn(BaseModel):
    body: ApplicationBody
    author_kind: Literal["ai", "human"] = "human"
    instruction: str | None = None
    base_number: int | None = None


class AckIn(BaseModel):
    section: str
    span: str | None = None
    kind: str
    message: str


class DecisionIn(BaseModel):
    comment: str | None = None
    targets: list[dict[str, Any]] = []


class PresetsIn(BaseModel):
    instructions: list[str]


# ---- 補助 -------------------------------------------------------------------------


async def _case(db: Db, user: User, case_no: str) -> Case:
    if await db.scalar(visible_cases(user).where(Case.case_no == case_no)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    case = await load_case(db, case_no)
    assert case is not None
    return case


async def _run(action: Any) -> Any:
    try:
        return await action
    except service.Forbidden as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません") from e
    except service.AppError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e


async def _names(db: Db, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {u.id: u.name for u in (await db.scalars(select(User).where(User.id.in_(ids)))).all()}


def _version_out(
    v: ApplicationVersion, result: CheckResult, names: dict[int, str], facts_hash: str
) -> VersionOut:
    return VersionOut(
        number=v.number, body=ApplicationBody.model_validate(v.body), author_kind=v.author_kind,  # type: ignore[arg-type]
        author_name=names.get(v.author_id) if v.author_id else None, instruction=v.instruction,
        check=result, acknowledged=v.acknowledged,
        open_blocks=[CheckIssue.model_validate(i) for i in service.open_blocks(result, v.acknowledged)],
        stale=v.facts_hash != facts_hash, model=v.model,
        cost_jpy=float(v.cost_jpy) if v.cost_jpy is not None else None, created_at=v.created_at,
    )  # fmt: skip


async def build_out(db: Db, case: Case, user: User) -> ApplicationOut:
    ctx, ev = await service.context_for(db, case)
    app = await service.application_of(db, case)
    versions: list[ApplicationVersion] = []
    steps: list[ApprovalStep] = []
    if app:
        versions = list((await db.scalars(
            select(ApplicationVersion).where(ApplicationVersion.application_id == app.id)
            .order_by(ApplicationVersion.number)
        )).all())  # fmt: skip
        steps = list((await db.scalars(
            select(ApprovalStep).where(ApprovalStep.application_id == app.id).order_by(ApprovalStep.id)
        )).all())  # fmt: skip
    ids = {v.author_id for v in versions if v.author_id} | {s.approver_id for s in steps}
    ids |= {int(r["approver_id"]) for r in (app.route if app else [])}
    names = await _names(db, ids)
    digest = ctx.sheet.digest()
    results = {v.number: service.recheck(ctx, v) for v in versions}
    current = versions[-1] if versions else None
    submitted = next((v for v in versions if app and v.id == app.submitted_version_id), None)

    tiers = {t.tier: t for t in (await db.scalars(select(ApprovalTier))).all()}
    route: list[RouteStepOut] = []
    if app and app.route and app.status in ("pending", "approved", "returned"):
        last = {s.step: s for s in steps if s.version_id == app.submitted_version_id}
        for i, r in enumerate(app.route):
            s = last.get(i)
            state: Literal["done", "current", "waiting", "returned"] = (
                "returned" if s and s.result == "returned" else "done" if s else
                "current" if app.status == "pending" and i == app.step else "waiting"
            )  # fmt: skip
            route.append(RouteStepOut(tier=r["tier"], title=tiers[r["tier"]].title if r["tier"] in tiers else None,
                                      approver_name=names.get(int(r["approver_id"])), state=state,
                                      comment=s.comment if s else None, at=s.at if s else None))  # fmt: skip
    else:
        approver_ids = {t.approver_id for t in tiers.values()}
        more = await _names(db, approver_ids)
        route = [RouteStepOut(tier=t, title=tiers[t].title, approver_name=more.get(tiers[t].approver_id),
                              state="waiting", comment=None, at=None) for t in ev.approval_route]  # fmt: skip

    ret = await service.last_return(db, app) if app else None
    chosen = ev.quotes.get(ev.chosen) if ev.chosen else None
    preset = await db.get(UserPreset, user.id)
    settings = get_settings()
    return ApplicationOut(
        status=app.status if app else "none",  # type: ignore[arg-type]
        case_status=case.status,
        selection=SelectionOut(
            quote_id=ev.chosen,
            supplier_name=ctx.sheet.suppliers.get(ev.chosen or ""),
            total=chosen.total if chosen else None,
            arrival=chosen.arrival.isoformat() if chosen and chosen.arrival else None,
            breakdown=[
                {"label": i.label, "amount": i.amount} for i in (chosen.breakdown if chosen else [])
            ],
            decision_amount=ev.decision_amount,
            recommended=ev.chosen == ev.recommendation.quote_id,
        ),
        facts=[FactOut(**f.__dict__) for f in ctx.sheet.facts],
        suppliers=ctx.sheet.suppliers,
        required_reasons=[
            ReasonOut(
                code=r.code,
                article=r.article,
                label=r.label,
                needs_judgment=r.code not in ctx.sheet.factual_reasons,
            )
            for r in ctx.required
        ],
        route=route,
        current=_version_out(current, results[current.number], names, digest) if current else None,
        submitted=_version_out(submitted, results[submitted.number], names, digest)
        if submitted
        else None,
        versions=[
            VersionBrief(
                number=v.number,
                author_kind=v.author_kind,
                author_name=names.get(v.author_id) if v.author_id else None,
                instruction=v.instruction,
                created_at=v.created_at,
                ok=results[v.number].ok,
            )
            for v in versions
        ],
        last_return=ReturnOut(
            comment=ret.comment or "",
            targets=ret.targets,
            by=names.get(ret.approver_id, ""),
            at=ret.at,
        )
        if ret and app and app.status == "returned"
        else None,
        can_edit=service.can_edit(user, case) and case.status in service.EDITABLE_CASE,
        is_owner=service.can_edit(user, case),
        can_approve=bool(app and service.current_approver(app) == user.id),
        lock_holder=await service.lock_holder(db, case, user),
        presets=preset.instructions if preset else [],
        ai_available=LLMService(settings, DbCallStore(db)).can_call_live(settings.llm_model_draft)
        or case.is_demo_fixture,
    )


def _sse(events: AsyncIterator[dict[str, Any]]) -> StreamingResponse:
    async def body() -> AsyncIterator[str]:
        async for e in events:
            yield f"data: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(
        body(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )  # fmt: skip


# ---- 申請書 -------------------------------------------------------------------------


@router.get("/cases/{case_no}/application", response_model=ApplicationOut)
async def get_application(case_no: str, db: Db, user: CurrentUser) -> ApplicationOut:
    return await build_out(db, await _case(db, user, case_no), user)


@router.post("/cases/{case_no}/selection", status_code=status.HTTP_204_NO_CONTENT)
async def post_selection(case_no: str, body: SelectionIn, db: Db, user: CurrentUser) -> Response:
    case = await _case(db, user, case_no)
    await _run(service.select_quote(db, case, user, body.quote, body.optional))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _editable(db: Db, case: Case, user: User) -> None:
    ok, holder = await service.lock(db, case, user)
    if not ok:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{holder}さんが編集中です")


@router.post("/cases/{case_no}/application/draft")
async def post_draft(case_no: str, body: DraftIn, db: Db, user: CurrentUser) -> StreamingResponse:
    """起草する。手順・本文・検証を流し、最後に新しい版として保存する。"""
    case = await _case(db, user, case_no)
    ctx, ev = await service.context_for(db, case)
    if ev.chosen is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "発注先が決まっていません（推薦が保留です）")
    await _editable(db, case, user)
    app = await _run(service.start(db, case, user, ev.chosen))
    await db.commit()
    app_id, user_id, digest = app.id, user.id, ctx.sheet.digest()
    settings = get_settings()

    async def events() -> AsyncIterator[dict[str, Any]]:
        async with get_sessionmaker()() as s2:
            llm = LLMService(settings, DbCallStore(s2))
            async for e in agent.draft(
                ctx, instruction=body.instruction, llm=llm, settings=settings
            ):
                if e["type"] == "result":
                    a2 = await s2.get_one(Application, app_id)
                    u2 = await s2.get_one(User, user_id)
                    v = await service.save_version(
                        s2, a2, body=ApplicationBody.model_validate(e["body"]),
                        author_kind=e["author"], user=u2, instruction=body.instruction or None,
                        result=CheckResult.model_validate(e["check"]), facts_hash=digest,
                        usage=e["usage"], base_number=None,
                    )  # fmt: skip
                    await s2.commit()
                    e = {**e, "version": v.number}
                yield e

    return _sse(events())


@router.post("/cases/{case_no}/application/revise")
async def post_revise(case_no: str, body: ReviseIn, db: Db, user: CurrentUser) -> StreamingResponse:
    """指示で直した案を流す（まだ版にしない。人が採用したら versions に保存する）。"""
    case = await _case(db, user, case_no)
    if not service.can_edit(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません")
    await _editable(db, case, user)
    app = await service.application_of(db, case)
    v = await service.latest_version(db, app) if app else None
    if v is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "先に下書きを作ってください")
    ctx, _ = await service.context_for(db, case)
    base = ApplicationBody.model_validate(v.body)
    await db.commit()
    settings = get_settings()

    async def events() -> AsyncIterator[dict[str, Any]]:
        async with get_sessionmaker()() as s2:
            llm = LLMService(settings, DbCallStore(s2))
            async for e in agent.revise(ctx, base, instruction=body.instruction, scope=body.scope,
                                        llm=llm, settings=settings):  # fmt: skip
                if e["type"] == "proposal":
                    await s2.commit()
                    e = {**e, "base_number": v.number}
                yield e

    return _sse(events())


@router.post("/cases/{case_no}/application/versions", response_model=ApplicationOut)
async def post_version(case_no: str, body: VersionIn, db: Db, user: CurrentUser) -> ApplicationOut:
    """人の編集、または AI の案の採用を、新しい版として保存する。"""
    case = await _case(db, user, case_no)
    if not service.can_edit(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません")
    await _editable(db, case, user)
    app = await service.application_of(db, case)
    if app is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "申請書がまだありません")
    ctx, _ = await service.context_for(db, case)
    result = service.check(body.body, ctx.sheet, ctx.required, ctx.all_supplier_names)
    await _run(service.save_version(
        db, app, body=body.body, author_kind=body.author_kind, user=user, instruction=body.instruction,
        result=result, facts_hash=ctx.sheet.digest(), usage=None, base_number=body.base_number,
    ))  # fmt: skip
    await db.commit()
    return await build_out(db, case, user)


@router.post(
    "/cases/{case_no}/application/versions/{number}/restore", response_model=ApplicationOut
)
async def restore_version(case_no: str, number: int, db: Db, user: CurrentUser) -> ApplicationOut:
    case = await _case(db, user, case_no)
    if not service.can_edit(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません")
    app = await service.application_of(db, case)
    old = await db.scalar(select(ApplicationVersion).where(
        ApplicationVersion.application_id == (app.id if app else -1), ApplicationVersion.number == number))  # fmt: skip
    if app is None or old is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "その版はありません")
    ctx, _ = await service.context_for(db, case)
    body = ApplicationBody.model_validate(old.body)
    result = service.check(body, ctx.sheet, ctx.required, ctx.all_supplier_names)
    await _run(service.save_version(
        db, app, body=body, author_kind="human", user=user, instruction=f"v{number} に戻す",
        result=result, facts_hash=ctx.sheet.digest(), usage=None, base_number=None,
    ))  # fmt: skip
    await db.commit()
    return await build_out(db, case, user)


@router.post("/cases/{case_no}/application/acknowledge", response_model=ApplicationOut)
async def post_ack(case_no: str, body: AckIn, db: Db, user: CurrentUser) -> ApplicationOut:
    case = await _case(db, user, case_no)
    if not service.can_edit(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません")
    app = await service.application_of(db, case)
    if app is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "申請書がまだありません")
    await _run(service.acknowledge(db, app, user, body.model_dump()))
    await db.commit()
    return await build_out(db, case, user)


@router.post("/cases/{case_no}/application/submit", response_model=ApplicationOut)
async def post_submit(case_no: str, db: Db, user: CurrentUser) -> ApplicationOut:
    case = await _case(db, user, case_no)
    await _run(service.submit(db, case, user))
    await service.unlock(db, case, user)
    await db.commit()
    return await build_out(db, case, user)


@router.post("/cases/{case_no}/application/approve", response_model=ApplicationOut)
async def post_approve(case_no: str, body: DecisionIn, db: Db, user: CurrentUser) -> ApplicationOut:
    case = await _case(db, user, case_no)
    await _run(service.approve(db, case, user, body.comment))
    await db.commit()
    return await build_out(db, case, user)


@router.post("/cases/{case_no}/application/return", response_model=ApplicationOut)
async def post_return(case_no: str, body: DecisionIn, db: Db, user: CurrentUser) -> ApplicationOut:
    case = await _case(db, user, case_no)
    await _run(service.return_(db, case, user, body.comment or "", body.targets))
    await db.commit()
    return await build_out(db, case, user)


@router.post("/cases/{case_no}/application/withdraw", response_model=ApplicationOut)
async def post_withdraw(case_no: str, db: Db, user: CurrentUser) -> ApplicationOut:
    case = await _case(db, user, case_no)
    await _run(service.withdraw(db, case, user))
    await db.commit()
    return await build_out(db, case, user)


@router.post("/cases/{case_no}/lock", status_code=status.HTTP_204_NO_CONTENT)
async def post_lock(case_no: str, db: Db, user: CurrentUser) -> Response:
    case = await _case(db, user, case_no)
    if not service.can_edit(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません")
    await _editable(db, case, user)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/cases/{case_no}/lock", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lock(case_no: str, db: Db, user: CurrentUser) -> Response:
    case = await _case(db, user, case_no)
    await service.unlock(db, case, user)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- 決裁者の一覧・人の定番の指示 --------------------------------------------------------


class ApprovalItemOut(BaseModel):
    case_no: str
    title: str
    supplier_name: str | None
    amount: int | None
    tier: str
    submitted_at: datetime | None
    buyer_name: str | None


@router.get("/approvals", response_model=list[ApprovalItemOut])
async def my_approvals(db: Db, user: CurrentUser) -> list[ApprovalItemOut]:
    out = []
    for case in await service.pending_for(db, user):
        case = await load_case(db, case.case_no)
        assert case is not None
        app = await service.application_of(db, case)
        _, ev = await service.evaluation_for(db, case)
        assert app is not None
        chosen = ev.quotes.get(app.quote_key)
        supplier = await db.get(Supplier, chosen.supplier) if chosen else None
        out.append(ApprovalItemOut(
            case_no=case.case_no, title=case.title,
            supplier_name=short_name(supplier.name) if supplier else None,
            amount=ev.decision_amount, tier=app.route[app.step]["tier"], submitted_at=app.updated_at,
            buyer_name=case.buyer.name if case.buyer else None,
        ))  # fmt: skip
    return out


@router.get("/me/presets", response_model=list[str])
async def get_presets(db: Db, user: CurrentUser) -> list[str]:
    p = await db.get(UserPreset, user.id)
    return p.instructions if p else []


@router.put("/me/presets", response_model=list[str])
async def put_presets(body: PresetsIn, db: Db, user: CurrentUser) -> list[str]:
    items = [s.strip() for s in body.instructions if s.strip()][:12]
    p = await db.get(UserPreset, user.id)
    if p is None:
        db.add(UserPreset(user_id=user.id, instructions=items))
    else:
        p.instructions = items
    await db.commit()
    return items
