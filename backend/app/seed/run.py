"""デモデータを DB に入れる。

    uv run python -m app.seed.run            # 空の DB に投入（データがあれば何もしない）
    uv run python -m app.seed.run --reset    # 全テーブルを空にしてから投入

基準日のデータを「今日」に合わせて週単位で平行移動してから入れる。
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, date, datetime, time
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import TOKYO, today
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.security import hash_password
from app.domain.loader import World, load_world
from app.ingest.fixtures import demo_truth, seed_documents
from app.models import (
    AppMeta,
    ApprovalTier,
    Base,
    BudgetAccount,
    Case,
    CaseEvent,
    CaseRequirement,
    Category,
    Department,
    Product,
    PurchaseOrder,
    Supplier,
    SupplierEvaluation,
    User,
)
from app.seed.background import seed_background
from app.seed.dates import DateMapper
from app.seed.history import evaluate, generate


def _at(d: date, hour: int = 9) -> datetime:
    return datetime.combine(d, time(hour), TOKYO).astimezone(UTC)


def _fixture_business_dates(world: World) -> list[date]:
    """営業日でなければならない基準案件の日付（起票・希望納期・見積日・納期・決裁日）。"""
    out: list[date] = []
    for c in world.cases:
        out += [c.created_on, c.request.desired_date]
        for q in c.quotes:
            out.append(q.issued_on)
            if q.delivery.kind != "unspecified":
                out.append(q.delivery.date)
        if c.approval:
            out.append(c.approval.approved_on)
    return out


async def reset(session: AsyncSession) -> None:
    tables = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
    await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


async def seed(session: AsyncSession, world: World, on: date | None = None) -> DateMapper:
    d = DateMapper(world.company.anchor, on or today())
    session.info["notify"] = False  # 過去の出来事なので通知は作らない

    settings = get_settings()
    pw = hash_password(settings.demo_password)

    session.add_all(
        Department(code=x.code, name=x.name, parent=x.parent) for x in world.company.departments
    )
    await session.flush()

    users: dict[str, User] = {}
    for p in world.company.users:
        users[p.login] = User(
            login=p.login,
            name=p.name,
            kana=p.kana,
            email=f"{p.login}@{world.company.company.email_domain}",
            role=p.role,
            department_code=p.department,
            title=p.title,
            tier=p.tier,
            password_hash=pw,
        )
    session.add_all(users.values())
    await session.flush()

    by_tier = {u.tier: u for u in users.values() if u.tier}
    session.add_all(
        ApprovalTier(tier=t.tier, min_amount=t.min, max_amount=t.max, title=t.title,
                     approver_id=by_tier[t.tier].id)
        for t in world.company.approval_tiers
    )  # fmt: skip

    categories = {
        c.code: Category(code=c.code, name=c.name, budget_account=c.budget_account)
        for c in world.catalog.categories
    }
    session.add_all(categories.values())
    session.add_all(
        Product(code=p.code, name=p.name, category_code=p.category, unit=p.unit,
                standard_unit_price=p.standard_unit_price)
        for p in world.catalog.products
    )  # fmt: skip
    session.add_all(
        Supplier(
            code=s.code, name=s.name, name_en=s.name_en, status=s.status,
            suspended_since=d(s.suspended_since) if s.suspended_since else None,
            rank=s.rank, quote_format=s.quote_format,
            contact_name=s.contact.name, contact_email=s.contact.email,
            categories=[categories[c] for c in s.categories],
        )
        for s in world.suppliers
    )  # fmt: skip
    fy = world.catalog.budgets.fiscal_year
    session.add_all(
        BudgetAccount(fiscal_year=fy, name=a.name, annual_amount=a.annual)
        for a in world.catalog.budgets.accounts
    )
    await session.flush()

    history = generate(world)
    for s in world.suppliers:
        n, ok = evaluate(history, s.code, world.company.anchor)
        session.add(
            SupplierEvaluation(
                supplier_code=s.code,
                as_of=d(world.company.anchor),
                rank=s.rank,
                orders_count=n,
                on_time_count=ok,
            )
        )
    session.add_all(
        PurchaseOrder(
            po_no=p.po_no, supplier_code=p.supplier_code, product_code=p.product_code,
            category_code=p.category_code, department_code=p.department_code,
            budget_account=p.budget_account, quantity=p.quantity, unit_price=p.unit_price,
            amount=p.amount, ordered_on=d(p.ordered_on), promised_on=d(p.promised_on),
            delivered_on=d(p.delivered_on) if p.delivered_on else None, case_no=p.case_no,
        )
        for p in history
    )  # fmt: skip

    for c in world.cases:
        case = Case(
            case_no=c.case_no, title=c.title, status=c.status, department_code=c.department,
            requester_id=users[c.requester].id, buyer_id=users[c.buyer].id,
            created_on=d(c.created_on), product_code=c.request.product,
            category_code=c.request.category, quantity=c.request.quantity, unit=c.request.unit,
            desired_date=d(c.request.desired_date), delivery_location=c.request.delivery_location,
            budget_account=c.request.budget_account, budget_amount=c.request.budget_amount,
            estimated_unit_price=c.request.estimated_unit_price,
            priorities=list(c.request.priorities), note=c.request.note, is_demo_fixture=True,
            requirements=[
                CaseRequirement(key=r.id, text=r.text, position=i)
                for i, r in enumerate(c.request.requirements)
            ],
        )  # fmt: skip
        session.add(case)
        await session.flush()
        events = [
            CaseEvent(case_id=case.id, at=_at(d(c.created_on), 9), actor_id=users[c.requester].id,
                      type="case.requested", data={}),
            CaseEvent(case_id=case.id, at=_at(d(c.created_on), 11), actor_id=users["okada"].id,
                      type="case.assigned", data={"buyer": c.buyer}),
        ]  # fmt: skip
        if c.approval:
            a = c.approval
            events.append(
                CaseEvent(case_id=case.id, at=_at(d(a.approved_on), 15),
                          actor_id=users[a.approver].id, type="approval.approved",
                          data={"tier": a.tier, "amount": a.amount, "quote": a.selected_quote})
            )  # fmt: skip
        session.add_all(events)
        truths: dict[str, dict[str, Any]] = {}
        for q in c.quotes:
            truths[q.id] = demo_truth(q, d)
        # 見積は原本の取り込みを通して作る（原本・読み取り・出所がそろう）
        await seed_documents(
            session, world, c, case, d, truths,
            at={q.id: _at(d(q.issued_on), 14) for q in c.quotes}, settings=settings,
        )  # fmt: skip

    # 一覧・ホーム・監査を埋める背景案件（正解評価には使わない）
    await seed_background(session, world, d, users, _at)

    session.add(
        AppMeta(key="demo", value={
            "anchor": world.company.anchor.isoformat(),
            "shift_days": d.offset_days,
            "fiscal_year": world.catalog.budgets.fiscal_year,
            "fiscal_year_start": d(world.company.company.fiscal_year_start).isoformat(),
            "seeded_at": datetime.now(UTC).isoformat(),
        })
    )  # fmt: skip
    await session.commit()
    return d


async def clear_mailbox() -> None:
    """手元のメールサーバ（Mailpit）も空にする。前の世界のメールが新しいデータに取り込まれないように。
    仕入先シミュレータは、シードし直したことを API から知って自分の記録を捨てる。"""
    import contextlib

    import httpx

    settings = get_settings()
    if settings.env == "test":
        return
    async with httpx.AsyncClient(timeout=5) as c:
        with contextlib.suppress(httpx.HTTPError):
            await c.delete(f"{settings.mailpit_url}/api/v1/messages")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="既存データを消してから投入する")
    args = parser.parse_args()
    world = load_world(get_settings().domain_dir)
    async with get_sessionmaker()() as session:
        if args.reset:
            await reset(session)
            await session.commit()
            await clear_mailbox()
        elif (await session.scalar(select(func.count()).select_from(User))) or 0:
            print("データが既にあるため投入しません（--reset で作り直せます）")
            return
        mapper = await seed(session, world)
        print(f"投入しました（基準日 {world.company.anchor} → {mapper(world.company.anchor)}）")


if __name__ == "__main__":
    asyncio.run(main())
