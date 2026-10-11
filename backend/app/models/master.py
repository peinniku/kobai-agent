from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Column, ForeignKey, String, Table, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

supplier_category = Table(
    "supplier_category",
    Base.metadata,
    Column("supplier_code", ForeignKey("supplier.code", ondelete="CASCADE"), primary_key=True),
    Column("category_code", ForeignKey("category.code"), primary_key=True),
)


class Category(Base):
    __tablename__ = "category"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str]
    budget_account: Mapped[str]


class Product(Base):
    __tablename__ = "product"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str]
    category_code: Mapped[str] = mapped_column(ForeignKey("category.code"))
    unit: Mapped[str] = mapped_column(String(8))
    standard_unit_price: Mapped[int | None]

    category: Mapped[Category] = relationship(lazy="joined")


class Supplier(Base):
    __tablename__ = "supplier"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str]
    name_en: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(16))  # active / suspended
    suspended_since: Mapped[date | None]
    rank: Mapped[str] = mapped_column(String(1))
    quote_format: Mapped[str] = mapped_column(String(16))
    contact_name: Mapped[str]
    contact_email: Mapped[str]

    categories: Mapped[list[Category]] = relationship(secondary=supplier_category, lazy="selectin")


class SupplierEvaluation(Base):
    """仕入先評価台帳（第 10 条）。月次で締める想定のスナップショット。

    納期遵守率は発注履歴から計算するが、判定には「締めた時点の値」を使う。
    """

    __tablename__ = "supplier_evaluation"
    __table_args__ = (UniqueConstraint("supplier_code", "as_of"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_code: Mapped[str] = mapped_column(ForeignKey("supplier.code", ondelete="CASCADE"))
    as_of: Mapped[date]
    rank: Mapped[str] = mapped_column(String(1))
    orders_count: Mapped[int]
    on_time_count: Mapped[int]

    @property
    def on_time_rate(self) -> int:
        return round(self.on_time_count * 100 / self.orders_count) if self.orders_count else 0


class BudgetAccount(Base):
    __tablename__ = "budget_account"
    __table_args__ = (UniqueConstraint("fiscal_year", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    fiscal_year: Mapped[int]
    name: Mapped[str]
    annual_amount: Mapped[int]


class ApprovalTier(Base):
    """第 18 条の決裁区分。max_amount が NULL なら上限なし。"""

    __tablename__ = "approval_tier"

    tier: Mapped[str] = mapped_column(String(2), primary_key=True)
    min_amount: Mapped[int]
    max_amount: Mapped[int | None]
    title: Mapped[str]
    approver_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))


class MasterChange(Base):
    """マスタの変更の記録（docs/m6_operations.md §7）。誰が・いつ・何を・なぜ。監査に出す。"""

    __tablename__ = "master_change"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # supplier / product / budget
    key: Mapped[str] = mapped_column(String(64))  # 仕入先コード・品目コード・予算科目
    field: Mapped[str] = mapped_column(String(32))
    before: Mapped[Any] = mapped_column(JSONB, nullable=True)
    after: Mapped[Any] = mapped_column(JSONB, nullable=True)
    reason: Mapped[str]
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    affected: Mapped[list[str]] = mapped_column(JSONB, default=list)  # 判定が変わった案件
