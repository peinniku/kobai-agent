from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select

from app.models import (
    ApprovalTier,
    BudgetAccount,
    Category,
    Product,
    PurchaseOrder,
    Supplier,
    SupplierEvaluation,
    User,
)
from app.modules.auth.deps import CurrentUser, Db
from app.modules.meta import demo_meta

router = APIRouter(prefix="/api", tags=["masters"])


class CategoryOut(BaseModel):
    code: str
    name: str
    budget_account: str


class ProductOut(BaseModel):
    code: str
    name: str
    category_code: str
    unit: str
    standard_unit_price: int | None


class EvaluationOut(BaseModel):
    as_of: date
    rank: str
    orders_count: int
    on_time_count: int
    on_time_rate: int
    meets_threshold: bool  # 第 10 条：85% 以上かつ評価 D でない


class SupplierOut(BaseModel):
    code: str
    name: str
    name_en: str | None
    status: str
    suspended_since: date | None
    rank: str
    quote_format: str
    contact_name: str
    contact_email: str
    categories: list[CategoryOut]
    evaluation: EvaluationOut | None


class PurchaseOrderOut(BaseModel):
    po_no: str
    product_code: str
    product_name: str
    quantity: int
    unit_price: int
    amount: int
    ordered_on: date
    promised_on: date
    delivered_on: date | None


class MonthlyOut(BaseModel):
    month: str  # YYYY-MM
    orders: int
    amount: int
    on_time: int
    delivered: int


class SupplierDetailOut(SupplierOut):
    recent_orders: list[PurchaseOrderOut]
    monthly: list[MonthlyOut]


class BudgetOut(BaseModel):
    name: str
    fiscal_year: int
    annual_amount: int
    executed_amount: int
    rate: float


class ApprovalTierOut(BaseModel):
    tier: str
    min_amount: int
    max_amount: int | None
    title: str
    approver_name: str


ON_TIME_THRESHOLD = 85


def _eval_out(e: SupplierEvaluation | None) -> EvaluationOut | None:
    if e is None:
        return None
    return EvaluationOut(
        as_of=e.as_of, rank=e.rank, orders_count=e.orders_count, on_time_count=e.on_time_count,
        on_time_rate=e.on_time_rate,
        meets_threshold=e.on_time_rate >= ON_TIME_THRESHOLD and e.rank != "D",
    )  # fmt: skip


async def latest_evaluations(db: Db) -> dict[str, SupplierEvaluation]:
    latest = (
        select(SupplierEvaluation.supplier_code, func.max(SupplierEvaluation.as_of).label("as_of"))
        .group_by(SupplierEvaluation.supplier_code)
        .subquery()
    )
    rows = await db.scalars(
        select(SupplierEvaluation).join(
            latest,
            (SupplierEvaluation.supplier_code == latest.c.supplier_code)
            & (SupplierEvaluation.as_of == latest.c.as_of),
        )
    )
    return {e.supplier_code: e for e in rows}


def _supplier_out(s: Supplier, e: SupplierEvaluation | None) -> SupplierOut:
    return SupplierOut(
        code=s.code, name=s.name, name_en=s.name_en, status=s.status,
        suspended_since=s.suspended_since, rank=s.rank, quote_format=s.quote_format,
        contact_name=s.contact_name, contact_email=s.contact_email,
        categories=[CategoryOut(code=c.code, name=c.name, budget_account=c.budget_account)
                    for c in s.categories],
        evaluation=_eval_out(e),
    )  # fmt: skip


@router.get("/categories", response_model=list[CategoryOut])
async def categories(db: Db, _: CurrentUser) -> list[CategoryOut]:
    rows = await db.scalars(select(Category).order_by(Category.code))
    return [CategoryOut(code=c.code, name=c.name, budget_account=c.budget_account) for c in rows]


@router.get("/products", response_model=list[ProductOut])
async def products(db: Db, _: CurrentUser) -> list[ProductOut]:
    rows = await db.scalars(select(Product).order_by(Product.code))
    return [
        ProductOut(code=p.code, name=p.name, category_code=p.category_code, unit=p.unit,
                   standard_unit_price=p.standard_unit_price)
        for p in rows
    ]  # fmt: skip


@router.get("/suppliers", response_model=list[SupplierOut])
async def suppliers(db: Db, _: CurrentUser) -> list[SupplierOut]:
    evals = await latest_evaluations(db)
    rows = await db.scalars(select(Supplier).order_by(Supplier.code))
    return [_supplier_out(s, evals.get(s.code)) for s in rows]


@router.get("/suppliers/{code}", response_model=SupplierDetailOut)
async def supplier_detail(code: str, db: Db, _: CurrentUser) -> SupplierDetailOut:
    s = await db.get(Supplier, code)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "仕入先が見つかりません")
    evals = await latest_evaluations(db)
    recent = (
        await db.execute(
            select(PurchaseOrder, Product.name)
            .join(Product, Product.code == PurchaseOrder.product_code)
            .where(PurchaseOrder.supplier_code == code)
            .order_by(PurchaseOrder.ordered_on.desc(), PurchaseOrder.po_no.desc())
            .limit(10)
        )
    ).all()
    since = (evals[code].as_of if code in evals else date.today()) - timedelta(days=365)
    month = func.to_char(PurchaseOrder.ordered_on, "YYYY-MM")
    delivered = PurchaseOrder.delivered_on.is_not(None)
    monthly = (
        await db.execute(
            select(
                month,
                func.count(),
                func.sum(PurchaseOrder.amount),
                func.count().filter(
                    delivered & (PurchaseOrder.delivered_on <= PurchaseOrder.promised_on)
                ),
                func.count().filter(delivered),
            )
            .where(PurchaseOrder.supplier_code == code, PurchaseOrder.ordered_on >= since)
            .group_by(month)
            .order_by(month)
        )
    ).all()
    base = _supplier_out(s, evals.get(code))
    return SupplierDetailOut(
        **base.model_dump(),
        recent_orders=[
            PurchaseOrderOut(
                po_no=po.po_no, product_code=po.product_code, product_name=name,
                quantity=po.quantity, unit_price=po.unit_price, amount=po.amount,
                ordered_on=po.ordered_on, promised_on=po.promised_on, delivered_on=po.delivered_on,
            )
            for po, name in recent
        ],
        monthly=[MonthlyOut(month=m, orders=n, amount=a or 0, on_time=ot, delivered=dl)
                 for m, n, a, ot, dl in monthly],
    )  # fmt: skip


@router.get("/budgets", response_model=list[BudgetOut])
async def budgets(db: Db, _: CurrentUser) -> list[BudgetOut]:
    meta = await demo_meta(db)
    executed = dict(
        (
            await db.execute(
                select(PurchaseOrder.budget_account, func.sum(PurchaseOrder.amount))
                .where(PurchaseOrder.ordered_on >= meta.fiscal_year_start)
                .group_by(PurchaseOrder.budget_account)
            )
        ).all()
    )
    rows = await db.scalars(
        select(BudgetAccount)
        .where(BudgetAccount.fiscal_year == meta.fiscal_year)
        .order_by(BudgetAccount.id)
    )
    out = []
    for b in rows:
        spent = int(executed.get(b.name, 0))
        out.append(BudgetOut(name=b.name, fiscal_year=b.fiscal_year, annual_amount=b.annual_amount,
                             executed_amount=spent, rate=round(spent / b.annual_amount, 4)))  # fmt: skip
    return out


@router.get("/approval-tiers", response_model=list[ApprovalTierOut])
async def approval_tiers(db: Db, _: CurrentUser) -> list[ApprovalTierOut]:
    rows = (
        await db.execute(
            select(ApprovalTier, User.name)
            .join(User, User.id == ApprovalTier.approver_id)
            .order_by(ApprovalTier.tier)
        )
    ).all()
    return [
        ApprovalTierOut(tier=t.tier, min_amount=t.min_amount, max_amount=t.max_amount, title=t.title,
                        approver_name=name)
        for t, name in rows
    ]  # fmt: skip
