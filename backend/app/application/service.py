"""申請書の業務処理（DB）：選定・版・提出・決裁・差し戻し・占有（docs/m4_application.md §5〜7）。"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.agent import DraftContext, demo_dates_of
from app.application.argument import build_argument
from app.application.facts import build_facts
from app.application.verify import ApplicationBody, CheckResult, check
from app.core.clock import today
from app.domain.rules import CaseEvaluation, CaseInput
from app.models import (
    Application,
    ApplicationVersion,
    AppMeta,
    ApprovalStep,
    ApprovalTier,
    Case,
    CaseEvent,
    CaseLock,
    Supplier,
    User,
)

LOCK_TTL = timedelta(minutes=5)
EDITABLE_CASE = {"comparing", "drafting", "returned"}


class AppError(Exception):
    """利用者に伝える操作の失敗（HTTP 409）。"""


class Forbidden(Exception):
    """権限がない（HTTP 403）。"""


# ---- 判定と事実 ----------------------------------------------------------------------


async def evaluation_for(db: AsyncSession, case: Case) -> tuple[CaseInput, CaseEvaluation]:
    from app.modules.cases.evaluation import build_input, judge_date_for, safe_evaluate

    c, _ = await build_input(db, case)
    return c, safe_evaluate(c, await judge_date_for(db, case))


async def context_for(db: AsyncSession, case: Case) -> tuple[DraftContext, CaseEvaluation]:
    c, ev = await evaluation_for(db, case)
    sheet = build_facts(c, ev)
    names = [n for (n,) in (await db.execute(select(Supplier.name))).all()]
    demo = None
    if case.is_demo_fixture:
        meta = await db.get(AppMeta, "demo")
        if meta:
            anchor = date.fromisoformat(meta.value["anchor"])
            demo = demo_dates_of(anchor, int(meta.value.get("shift_days", 0)))
    argument = build_argument(ev, sheet, ev.required_reasons)
    return DraftContext(sheet, ev.required_reasons, names, demo, argument), ev


def recheck(ctx: DraftContext, version: ApplicationVersion) -> CheckResult:
    """版を、いまの事実で検証し直す（書いた後に見積や選択が変わったときのため）。"""
    return check(
        ApplicationBody.model_validate(version.body),
        ctx.sheet,
        ctx.required,
        ctx.all_supplier_names,
    )


# 人が原本と照らして「確認済み」にできる指摘。理由の欠け・記入欄は、書くまで提出できない
ACKNOWLEDGEABLE = {"number", "date", "name", "citation", "attribution"}


def open_blocks(result: CheckResult, acknowledged: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """人が確認済みにしていない、止める指摘。"""
    acks = {
        (a.get("section"), a.get("span"), a.get("kind"))
        for a in acknowledged
        if a.get("kind") in ACKNOWLEDGEABLE
    }
    return [i.model_dump() for i in result.blocking if (i.section, i.span, i.kind) not in acks]


# ---- 選定 ---------------------------------------------------------------------------


def can_edit(user: User, case: Case) -> bool:
    return user.role == "admin" or (user.role == "buyer" and case.buyer_id == user.id)


async def select_quote(
    db: AsyncSession, case: Case, user: User, quote: str | None, optional: dict[str, list[str]]
) -> None:
    if not can_edit(user, case):
        raise Forbidden
    if case.status not in EDITABLE_CASE:
        raise AppError("承認待ち・承認済みの案件は、発注先を変えられません")
    before = (case.selected_quote_key, case.optional_options)
    case.selected_quote_key, case.optional_options = quote, optional
    c, _ = await evaluation_for(db, case)
    from app.domain.rules import evaluate

    try:
        evaluate(c, today())
    except ValueError as e:
        case.selected_quote_key, case.optional_options = before
        raise AppError(str(e)) from e
    db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="selection.changed",
                     data={"quote": quote, "optional": optional}))  # fmt: skip
    await db.flush()


# ---- 申請書と版 ----------------------------------------------------------------------


async def application_of(db: AsyncSession, case: Case) -> Application | None:
    return await db.scalar(select(Application).where(Application.case_id == case.id))


async def latest_version(db: AsyncSession, app: Application) -> ApplicationVersion | None:
    return await db.scalar(
        select(ApplicationVersion)
        .where(ApplicationVersion.application_id == app.id)
        .order_by(ApplicationVersion.number.desc())
        .limit(1)
    )


async def start(db: AsyncSession, case: Case, user: User, chosen: str) -> Application:
    """申請書を作り始める（案件は「申請書作成中」へ）。すでにあれば選んだ見積だけ合わせる。"""
    if not can_edit(user, case):
        raise Forbidden
    if case.status not in EDITABLE_CASE:
        raise AppError("この案件はいま申請書を作れる状態ではありません")
    app = await application_of(db, case)
    if app is None:
        app = Application(case_id=case.id, status="drafting", quote_key=chosen, route=[], step=0)
        db.add(app)
    app.quote_key = chosen
    if case.status == "comparing":
        case.status = "drafting"
        db.add(
            CaseEvent(
                case_id=case.id,
                actor_id=user.id,
                type="application.started",
                data={"quote": chosen},
            )
        )
    await db.flush()
    return app


async def save_version(
    db: AsyncSession, app: Application, *, body: ApplicationBody, author_kind: str,
    user: User | None, instruction: str | None, result: CheckResult, facts_hash: str,
    usage: dict[str, Any] | None, base_number: int | None,
) -> ApplicationVersion:  # fmt: skip
    """新しい版を保存する。base_number が最新でなければ（誰かが先に保存した）断る。"""
    latest = await latest_version(db, app)
    number = latest.number if latest else 0
    if base_number is not None and base_number != number:
        raise AppError(f"ほかの人が先に保存しました（いまは v{number}）。最新を読み直してください")
    u = usage or {}
    v = ApplicationVersion(
        application_id=app.id, number=number + 1, body=body.model_dump(), author_kind=author_kind,
        author_id=user.id if user else None, instruction=instruction, check=result.model_dump(),
        acknowledged=[], facts_hash=facts_hash, model=u.get("model"),
        input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0),
        cost_jpy=u.get("cost_jpy"),
    )  # fmt: skip
    db.add(v)
    await db.flush()
    return v


async def acknowledge(
    db: AsyncSession, app: Application, user: User, issue: dict[str, Any]
) -> ApplicationVersion:
    """止める指摘を、人が根拠を確かめたうえで解除する（記録に残し、決裁者にも見せる）。"""
    if issue.get("kind") not in ACKNOWLEDGEABLE:
        raise AppError("この箇所は確認済みにできません。本文に理由を書いてから提出してください")
    v = await latest_version(db, app)
    if v is None:
        raise AppError("申請書がまだありません")
    ack = {"section": issue.get("section"), "span": issue.get("span"), "kind": issue.get("kind"),
           "message": issue.get("message"), "by": user.name,
           "at": datetime.now(UTC).isoformat(timespec="seconds")}  # fmt: skip
    v.acknowledged = [*v.acknowledged, ack]
    await db.flush()
    return v


# ---- 提出と決裁 -----------------------------------------------------------------------


async def submit(db: AsyncSession, case: Case, user: User) -> Application:
    if not can_edit(user, case):
        raise Forbidden
    app = await application_of(db, case)
    v = await latest_version(db, app) if app else None
    if app is None or v is None:
        raise AppError("申請書がまだありません")
    if app.status not in ("drafting", "returned"):
        raise AppError("この申請書はいま提出できる状態ではありません")
    ctx, ev = await context_for(db, case)
    if ev.chosen != app.quote_key:
        raise AppError("発注先の選択が申請書と違います。書き直してから提出してください")
    result = recheck(ctx, v)
    blocks = open_blocks(result, v.acknowledged)
    if blocks:
        raise AppError(f"検証で止まっている箇所が {len(blocks)} か所あります")
    approvers = {t.tier: t.approver_id for t in (await db.scalars(select(ApprovalTier))).all()}
    app.route = [{"tier": t, "approver_id": approvers[t]} for t in ev.approval_route]
    app.step, app.status, app.submitted_version_id = 0, "pending", v.id
    v.check = result.model_dump()
    case.status = "pending_approval"
    db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="application.submitted",
                     data={"version": v.number, "amount": ev.decision_amount,
                           "route": [s["tier"] for s in app.route],
                           "approver": app.route[0]["approver_id"] if app.route else None}))  # fmt: skip
    await db.flush()
    return app


def current_approver(app: Application) -> int | None:
    if app.status != "pending" or app.step >= len(app.route):
        return None
    return int(app.route[app.step]["approver_id"])


async def approve(db: AsyncSession, case: Case, user: User, comment: str | None) -> Application:
    app = await application_of(db, case)
    if app is None or current_approver(app) != user.id:
        raise Forbidden
    assert app.submitted_version_id is not None
    tier = app.route[app.step]["tier"]
    db.add(ApprovalStep(application_id=app.id, version_id=app.submitted_version_id, step=app.step,
                        tier=tier, approver_id=user.id, result="approved", comment=comment, targets=[]))  # fmt: skip
    if app.step + 1 < len(app.route):
        app.step += 1
        db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="approval.step_approved",
                         data={"tier": tier, "next": app.route[app.step]["tier"],
                               "next_approver": app.route[app.step]["approver_id"]}))  # fmt: skip
    else:
        app.status = "approved"
        case.status = "approved"
        _, ev = await evaluation_for(db, case)
        from app.modules.cases.evaluation import evaluation_out

        app.snapshot = (await evaluation_out(db, case, today())).model_dump(mode="json")
        db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="approval.approved",
                         data={"tier": tier, "amount": ev.decision_amount, "quote": app.quote_key}))  # fmt: skip
    await db.flush()
    return app


async def return_(
    db: AsyncSession, case: Case, user: User, comment: str, targets: list[dict[str, Any]]
) -> Application:
    app = await application_of(db, case)
    if app is None or current_approver(app) != user.id:
        raise Forbidden
    if not comment.strip():
        raise AppError("差し戻しの理由を書いてください")
    assert app.submitted_version_id is not None
    tier = app.route[app.step]["tier"]
    db.add(ApprovalStep(application_id=app.id, version_id=app.submitted_version_id, step=app.step,
                        tier=tier, approver_id=user.id, result="returned", comment=comment, targets=targets))  # fmt: skip
    app.status, app.step = "returned", 0
    case.status = "returned"
    db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="approval.returned",
                     data={"tier": tier, "comment": comment}))  # fmt: skip
    await db.flush()
    return app


async def withdraw(db: AsyncSession, case: Case, user: User) -> Application:
    """提出を取り下げて作成中に戻す（決裁の前だけ）。"""
    if not can_edit(user, case):
        raise Forbidden
    app = await application_of(db, case)
    if app is None or app.status != "pending":
        raise AppError("承認待ちの申請書ではありません")
    waiting = current_approver(app)
    app.status, app.step = "drafting", 0
    case.status = "drafting"
    db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="application.withdrawn",
                     data={"approver": waiting}))  # fmt: skip
    await db.flush()
    return app


async def last_return(db: AsyncSession, app: Application) -> ApprovalStep | None:
    return await db.scalar(
        select(ApprovalStep)
        .where(ApprovalStep.application_id == app.id, ApprovalStep.result == "returned")
        .order_by(ApprovalStep.id.desc())
        .limit(1)
    )


async def pending_for(db: AsyncSession, user: User) -> list[Case]:
    """この人の番になっている承認待ち。"""
    apps = (await db.scalars(select(Application).where(Application.status == "pending"))).all()
    ids = [a.case_id for a in apps if current_approver(a) == user.id]
    if not ids:
        return []
    return list((await db.scalars(select(Case).where(Case.id.in_(ids)))).all())


# ---- 占有 ---------------------------------------------------------------------------


async def lock(db: AsyncSession, case: Case, user: User) -> tuple[bool, str | None]:
    """占有を取る（または延ばす）。ほかの人が持っていれば (False, その人の名前)。

    1 文の upsert で取る（開き直しなどで取る・離すが重なっても、行の取り合いで失敗しない）。"""
    from sqlalchemy.dialects.postgresql import insert

    now = datetime.now(UTC)
    stmt = insert(CaseLock).values(case_id=case.id, user_id=user.id, expires_at=now + LOCK_TTL)
    stmt = stmt.on_conflict_do_update(
        index_elements=[CaseLock.case_id],
        set_={"user_id": stmt.excluded.user_id, "expires_at": stmt.excluded.expires_at},
        where=(CaseLock.user_id == user.id) | (CaseLock.expires_at <= now),
    ).returning(CaseLock.user_id)
    if (await db.execute(stmt)).scalar_one_or_none() is not None:
        return True, None
    holder = await db.scalar(
        select(User).join(CaseLock, CaseLock.user_id == User.id).where(CaseLock.case_id == case.id)
    )
    return False, holder.name if holder else None


async def unlock(db: AsyncSession, case: Case, user: User) -> None:
    from sqlalchemy import delete

    cond = CaseLock.case_id == case.id
    if user.role != "admin":
        cond = cond & (CaseLock.user_id == user.id)
    await db.execute(delete(CaseLock).where(cond))


async def lock_holder(db: AsyncSession, case: Case, user: User) -> str | None:
    row = await db.get(CaseLock, case.id)
    if row and row.user_id != user.id and row.expires_at > datetime.now(UTC):
        holder = await db.get(User, row.user_id)
        return holder.name if holder else "ほかの人"
    return None


async def version_count(db: AsyncSession, app: Application) -> int:
    return (
        await db.scalar(
            select(func.count()).select_from(ApplicationVersion)
            .where(ApplicationVersion.application_id == app.id)
        )
    ) or 0  # fmt: skip
