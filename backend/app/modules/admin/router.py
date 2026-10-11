from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app.admin import corrections, masters, system
from app.core import clock
from app.core.config import get_settings
from app.ingest.service import load_case, read_in_background
from app.models import (
    Application,
    ApplicationVersion,
    AuthSession,
    Case,
    CaseEvent,
    LlmCall,
    MasterChange,
    User,
)
from app.modules.auth.deps import AdminUser, Db

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminUserOut(BaseModel):
    id: int
    login: str
    name: str
    email: str
    role: str
    title: str
    tier: str | None
    department_name: str
    is_active: bool
    last_seen_at: datetime | None
    active_sessions: int


@router.get("/users", response_model=list[AdminUserOut])
async def users(db: Db, _: AdminUser) -> list[AdminUserOut]:
    now = clock.now()
    live = AuthSession.revoked_at.is_(None) & (AuthSession.expires_at > now)
    stats = (
        select(
            AuthSession.user_id,
            func.max(AuthSession.last_seen_at).label("last_seen_at"),
            func.count().filter(live).label("active"),
        )
        .group_by(AuthSession.user_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(User, stats.c.last_seen_at, stats.c.active)
            .outerjoin(stats, stats.c.user_id == User.id)
            .order_by(User.id)
        )
    ).all()
    return [
        AdminUserOut(
            id=u.id, login=u.login, name=u.name, email=u.email, role=u.role, title=u.title,
            tier=u.tier, department_name=u.department.name, is_active=u.is_active,
            last_seen_at=seen, active_sessions=active or 0,
        )
        for u, seen, active in rows
    ]  # fmt: skip


# ---- 監査（docs/m6_operations.md §5.1） ------------------------------------------------

KINDS = {
    "case": "case.", "quote": "quote.", "mail": ("mail.", "rfq."), "inquiry": "inquiry.",
    "application": ("application.", "selection."), "approval": "approval.", "admin": "admin.",
    "master": "master.",
}  # fmt: skip


class AuditEventOut(BaseModel):
    id: int
    at: datetime
    case_no: str
    case_title: str
    actor_name: str | None
    actor_role: str | None
    type: str
    data: dict[str, Any]


class AuditEventsOut(BaseModel):
    items: list[AuditEventOut]
    next_before: str | None  # 続きを読むときに渡す位置（「日時|ID」。これより古いもの）


@router.get("/audit/events", response_model=AuditEventsOut)
async def audit_events(
    db: Db,
    _: AdminUser,
    days: int = 90,
    case_no: str | None = None,
    actor: str | None = None,
    kind: str | None = None,
    before: str | None = None,
    limit: int = 100,
) -> AuditEventsOut:
    limit = max(1, min(limit, 5000))
    stmt = (
        select(CaseEvent, Case, User)
        .join(Case, Case.id == CaseEvent.case_id)
        .outerjoin(User, User.id == CaseEvent.actor_id)
        .where(CaseEvent.at >= clock.now() - timedelta(days=days))
        .order_by(CaseEvent.at.desc(), CaseEvent.id.desc())
        .limit(limit + 1)
    )
    if case_no:
        stmt = stmt.where(Case.case_no == case_no)
    if actor:
        stmt = (
            stmt.where(User.login == actor)
            if actor != "system"
            else stmt.where(CaseEvent.actor_id.is_(None))
        )
    if kind in KINDS:
        prefixes = KINDS[kind]
        prefixes = (prefixes,) if isinstance(prefixes, str) else prefixes
        stmt = stmt.where(or_(*(CaseEvent.type.startswith(p) for p in prefixes)))
    if before and "|" in before:
        at_s, id_s = before.rsplit("|", 1)
        at, eid = datetime.fromisoformat(at_s), int(id_s)
        stmt = stmt.where(or_(CaseEvent.at < at, (CaseEvent.at == at) & (CaseEvent.id < eid)))
    rows = (await db.execute(stmt)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditEventsOut(
        items=[
            AuditEventOut(id=e.id, at=e.at, case_no=c.case_no, case_title=c.title,
                          actor_name=u.name if u else None, actor_role=u.role if u else None,
                          type=e.type, data=e.data or {})
            for e, c, u in rows
        ],
        next_before=f"{rows[-1][0].at.isoformat()}|{rows[-1][0].id}" if more and rows else None,
    )  # fmt: skip


REASON = {
    "A7-2": ("第7条2項", "相見積の社数が足りない理由（特命理由）"),
    "A10": ("第10条", "評価基準に届かない取引先を選ぶ理由"),
    "A11": ("第11条", "希望納期に間に合わない見積を選ぶ理由"),
    "A13-3": ("第13条3項", "最安ではない見積を選ぶ理由"),
    "A14": ("第14条", "標準単価の 120% を超える理由"),
}
ACK_KIND = {
    "number": "数字",
    "date": "日付",
    "name": "社名",
    "citation": "引用",
    "attribution": "取り違え",
}


class JudgmentOut(BaseModel):
    at: datetime
    case_no: str
    case_title: str
    by: str | None
    kind: str  # reason / acknowledged / undone / correction
    label: str
    text: str


@router.get("/audit/judgments", response_model=list[JudgmentOut])
async def audit_judgments(db: Db, _: AdminUser, days: int = 90) -> list[JudgmentOut]:
    """人の判断の記録：規程が理由を求めたところに書いた理由、検証の指摘を人が確認したもの、
    照会の回答の取り消し、管理者の是正。監査で最初に見たいもの。"""
    since = clock.now() - timedelta(days=days)
    out: list[JudgmentOut] = []
    rows = (
        await db.execute(
            select(Application, Case, ApplicationVersion)
            .join(Case, Case.id == Application.case_id)
            .join(ApplicationVersion, ApplicationVersion.id == Application.submitted_version_id)
            .where(ApplicationVersion.created_at >= since)
        )
    ).all()
    buyers = {u.id: u.name for u in (await db.scalars(select(User))).all()}
    for _app, c, v in rows:
        for code, text in (v.body or {}).get("special_reasons", {}).items():
            art, label = REASON.get(code, (code, "理由"))
            out.append(JudgmentOut(at=v.created_at, case_no=c.case_no, case_title=c.title,
                                   by=buyers.get(c.buyer_id or 0), kind="reason",
                                   label=f"{art}：{label}", text=str(text)))  # fmt: skip
        for a in v.acknowledged or []:
            out.append(JudgmentOut(
                at=datetime.fromisoformat(a["at"]) if a.get("at") else v.created_at,
                case_no=c.case_no, case_title=c.title, by=a.get("by"), kind="acknowledged",
                label=f"検証の指摘（{ACK_KIND.get(a.get('kind', ''), a.get('kind', ''))}）を確認済みにした",
                text=f"{a.get('message', '')}" + (f"「{a['span']}」" if a.get("span") else ""),
            ))  # fmt: skip
    for e, c, u in (
        await db.execute(
            select(CaseEvent, Case, User).join(Case, Case.id == CaseEvent.case_id)
            .outerjoin(User, User.id == CaseEvent.actor_id)
            .where(CaseEvent.at >= since,
                   or_(CaseEvent.type == "inquiry.undone", CaseEvent.type.startswith("admin.")))
        )
    ).all():  # fmt: skip
        d = e.data or {}
        if e.type == "inquiry.undone":
            out.append(JudgmentOut(at=e.at, case_no=c.case_no, case_title=c.title, by=u.name if u else None,
                                   kind="undone", label="照会の回答で補った値を取り消した",
                                   text=f"見積 {d.get('quote', '')}"))  # fmt: skip
        else:
            out.append(JudgmentOut(at=e.at, case_no=c.case_no, case_title=c.title, by=u.name if u else None,
                                   kind="correction", label=str(d.get("label", e.type)),
                                   text=str(d.get("reason", ""))))  # fmt: skip
    for m, name in (
        await db.execute(
            select(MasterChange, User.name).join(User, User.id == MasterChange.user_id)
            .where(MasterChange.at >= since)
        )
    ).all():  # fmt: skip
        out.append(JudgmentOut(
            at=m.at, case_no=", ".join(m.affected or []) or "—", case_title=f"マスタ：{m.kind} {m.key}",
            by=name, kind="master", label=f"{FIELD_LABEL.get(m.field, m.field)}を変えた（{m.before} → {m.after}）",
            text=m.reason,
        ))  # fmt: skip
    return sorted(out, key=lambda j: j.at, reverse=True)


class LlmCallOut(BaseModel):
    at: datetime
    task: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cost_jpy: float | None


class LlmCallsOut(BaseModel):
    items: list[LlmCallOut]
    total_cost_jpy: float
    calls: int


@router.get("/audit/llm", response_model=LlmCallsOut)
async def audit_llm(db: Db, _: AdminUser, days: int = 7) -> LlmCallsOut:
    """実際に呼んだ LLM（記録の再生・キャッシュは数えない。それは呼んでいないので）。"""
    rows = (
        await db.scalars(
            select(LlmCall).where(LlmCall.created_at >= clock.now() - timedelta(days=days))
            .order_by(LlmCall.created_at.desc()).limit(500)
        )
    ).all()  # fmt: skip
    return LlmCallsOut(
        items=[
            LlmCallOut(
                at=r.created_at,
                task=r.task,
                provider=r.provider,
                model=r.model,
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
                latency_ms=r.latency_ms,
                cost_jpy=float(r.cost_jpy) if r.cost_jpy is not None else None,
            )
            for r in rows
        ],
        total_cost_jpy=round(sum(float(r.cost_jpy or 0) for r in rows), 2),
        calls=len(rows),
    )


# ---- 状態是正（§5.2） ------------------------------------------------------------------


class CorrectionOptionOut(BaseModel):
    action: str
    target: str | None
    label: str
    effect: str


class CorrectionIn(BaseModel):
    action: str
    target: str | None = None
    reason: str


async def _admin_case(db: Db, case_no: str) -> Case:
    case = await load_case(db, case_no)
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    return case


@router.get("/cases/{case_no}/corrections", response_model=list[CorrectionOptionOut])
async def correction_options(case_no: str, db: Db, _: AdminUser) -> list[CorrectionOptionOut]:
    case = await _admin_case(db, case_no)
    return [CorrectionOptionOut(**o.__dict__) for o in await corrections.options(db, case)]


@router.post("/cases/{case_no}/corrections", response_model=CorrectionOptionOut)
async def correct(
    case_no: str, body: CorrectionIn, db: Db, admin: AdminUser, background: BackgroundTasks
) -> CorrectionOptionOut:
    case = await _admin_case(db, case_no)
    try:
        opt, reread = await corrections.apply(
            db, case, admin, body.action, body.target, body.reason
        )
    except corrections.CorrectionError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    await db.commit()
    for key in reread:
        background.add_task(read_in_background, case.case_no, key, get_settings())
    return CorrectionOptionOut(**opt.__dict__)


# ---- システム状態（§6） ------------------------------------------------------------------


class SystemItemOut(BaseModel):
    label: str
    value: str
    level: str
    case_no: str | None


class SystemSectionOut(BaseModel):
    key: str
    title: str
    level: str
    items: list[SystemItemOut]
    meter: tuple[float, float] | None


class SystemOut(BaseModel):
    checked_at: datetime
    level: str  # 全体：ok / warn / error
    problems: list[SystemItemOut]  # 確かめてほしいこと（上に出す）
    sections: list[SystemSectionOut]


@router.get("/system", response_model=SystemOut)
async def system_status(db: Db, _: AdminUser) -> SystemOut:
    sections = await system.status(db)
    out = [
        SystemSectionOut(key=s.key, title=s.title, level=s.level, meter=s.meter,
                         items=[SystemItemOut(**i.__dict__) for i in s.items])
        for s in sections
    ]  # fmt: skip
    problems = [i for s in out for i in s.items if i.level != "ok"]
    levels = {s.level for s in out}
    return SystemOut(
        checked_at=clock.now(),
        level="error" if "error" in levels else "warn" if "warn" in levels else "ok",
        problems=problems,
        sections=out,
    )


@router.post("/system/check", response_model=dict[str, int])
async def system_check(db: Db, _: AdminUser) -> dict[str, int]:
    """定期の点検をいま走らせる。"""
    got = await system.check_once(db)
    await db.commit()
    return got


# ---- マスタの編集（§7） ------------------------------------------------------------------


class MasterIn(BaseModel):
    kind: Literal["supplier", "product", "budget"]
    key: str
    changes: dict[str, Any]
    reason: str = ""


class DiffOut(BaseModel):
    field: str
    label: str
    text: str


class ImpactOut(BaseModel):
    case_no: str
    title: str
    lines: list[str]


class MasterPreviewOut(BaseModel):
    diffs: list[DiffOut]
    impacts: list[ImpactOut]


class MasterChangeOut(BaseModel):
    at: datetime
    kind: str
    key: str
    label: str
    before: Any
    after: Any
    reason: str
    by: str
    affected: list[str]


def _preview_out(ds: list[masters.Diff], imp: list[masters.Impact]) -> MasterPreviewOut:
    return MasterPreviewOut(
        diffs=[DiffOut(field=d.field, label=d.label, text=d.text) for d in ds],
        impacts=[ImpactOut(case_no=i.case_no, title=i.title, lines=i.lines) for i in imp],
    )


@router.post("/masters/preview", response_model=MasterPreviewOut)
async def master_preview(body: MasterIn, db: Db, _: AdminUser) -> MasterPreviewOut:
    """保存の前に：何が変わり、進行中のどの案件の判定が変わるか（データは変えない）。"""
    try:
        ds = await masters.diffs(db, body.kind, body.key, body.changes)
        imp = await masters.impact(db, body.kind, body.key, ds)
    except masters.MasterError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    await db.rollback()
    return _preview_out(ds, imp)


@router.post("/masters/apply", response_model=MasterPreviewOut)
async def master_apply(body: MasterIn, db: Db, admin: AdminUser) -> MasterPreviewOut:
    try:
        ds, imp = await masters.apply(db, body.kind, body.key, body.changes, body.reason, admin)
    except masters.MasterError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    await db.commit()
    return _preview_out(ds, imp)


FIELD_LABEL = {"status": "取引状態", "contact_name": "担当者", "contact_email": "メール",
               "categories": "取扱品類", "standard_unit_price": "標準単価", "annual_amount": "年間予算"}  # fmt: skip


@router.get("/masters/history", response_model=list[MasterChangeOut])
async def master_history(
    db: Db, _: AdminUser, kind: str | None = None, key: str | None = None
) -> list[MasterChangeOut]:
    stmt = select(MasterChange, User.name).join(User, User.id == MasterChange.user_id)
    if kind:
        stmt = stmt.where(MasterChange.kind == kind)
    if key:
        stmt = stmt.where(MasterChange.key == key)
    rows = (await db.execute(stmt.order_by(MasterChange.at.desc()).limit(200))).all()
    return [
        MasterChangeOut(at=m.at, kind=m.kind, key=m.key, label=FIELD_LABEL.get(m.field, m.field),
                        before=m.before, after=m.after, reason=m.reason, by=name, affected=m.affected or [])
        for m, name in rows
    ]  # fmt: skip
