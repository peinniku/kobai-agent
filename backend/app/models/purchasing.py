from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamped
from app.models.master import Product, Supplier
from app.models.org import Department, User


class PurchaseOrder(Base):
    """過去の発注。仕入先の納期遵守率・科目別の執行額・価格履歴はここから導く。"""

    __tablename__ = "purchase_order"
    __table_args__ = (
        Index("ix_po_supplier_ordered", "supplier_code", "ordered_on"),
        Index("ix_po_account_ordered", "budget_account", "ordered_on"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    po_no: Mapped[str] = mapped_column(String(24), unique=True)
    supplier_code: Mapped[str] = mapped_column(ForeignKey("supplier.code"))
    product_code: Mapped[str] = mapped_column(ForeignKey("product.code"))
    category_code: Mapped[str] = mapped_column(ForeignKey("category.code"))
    department_code: Mapped[str] = mapped_column(ForeignKey("department.code"))
    budget_account: Mapped[str]
    quantity: Mapped[int]
    unit_price: Mapped[int]
    amount: Mapped[int]
    ordered_on: Mapped[date]
    promised_on: Mapped[date]
    delivered_on: Mapped[date | None]
    case_no: Mapped[str | None] = mapped_column(String(24))

    supplier: Mapped[Supplier] = relationship(lazy="raise")
    product: Mapped[Product] = relationship(lazy="raise")


class Case(Timestamped, Base):
    """購買案件（稟議）。M1 では依頼書の部分だけを持つ。見積は M3 で追加する。"""

    __tablename__ = "purchase_case"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_no: Mapped[str] = mapped_column(String(24), unique=True)
    title: Mapped[str]
    status: Mapped[str] = mapped_column(String(24), index=True)
    department_code: Mapped[str] = mapped_column(ForeignKey("department.code"))
    requester_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    buyer_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_on: Mapped[date]
    product_code: Mapped[str] = mapped_column(ForeignKey("product.code"))
    category_code: Mapped[str] = mapped_column(ForeignKey("category.code"))
    quantity: Mapped[int]
    unit: Mapped[str] = mapped_column(String(8))
    desired_date: Mapped[date]
    delivery_location: Mapped[str]
    budget_account: Mapped[str]
    budget_amount: Mapped[int]
    estimated_unit_price: Mapped[int]
    priorities: Mapped[list[str]] = mapped_column(JSONB, default=list)
    note: Mapped[str | None]
    # 楽観ロック：更新のたびに +1。古い版からの更新は 409 にする。
    version: Mapped[int] = mapped_column(default=1)
    is_demo_fixture: Mapped[bool] = mapped_column(default=False)
    # 人の選択（M4）：発注先の見積（未選択なら推薦）と、見積ごとに付けた任意オプション
    selected_quote_key: Mapped[str | None] = mapped_column(String(24))
    optional_options: Mapped[dict[str, list[str]]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )

    department: Mapped[Department] = relationship(lazy="joined")
    requester: Mapped[User] = relationship(foreign_keys=[requester_id], lazy="joined")
    buyer: Mapped[User | None] = relationship(foreign_keys=[buyer_id], lazy="joined")
    product: Mapped[Product] = relationship(lazy="joined")
    requirements: Mapped[list[CaseRequirement]] = relationship(
        lazy="selectin", order_by="CaseRequirement.position", cascade="all, delete-orphan"
    )

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class CaseRequirement(Base):
    __tablename__ = "case_requirement"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("purchase_case.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(32))
    text: Mapped[str]
    position: Mapped[int]


class CaseEvent(Base):
    """案件で起きたことの記録（追記のみ）。履歴・通知・監査・作業時間の実測はここから導く。"""

    __tablename__ = "case_event"
    __table_args__ = (Index("ix_case_event_case_at", "case_id", "at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("purchase_case.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    type: Mapped[str] = mapped_column(String(48))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    actor: Mapped[User | None] = relationship(lazy="joined")


class CaseQuote(Base):
    """案件に取り込んだ見積。内容は判定エンジンの入力（app.domain.schema.Quote）の JSON。

    状態：reading（読み取り中）→ review（確認待ち）→ active（比較に入る）／ cancelled（取消）。
    data は確定した値、provenance は項目ごとの出所（原本の引用・人の修正）。
    """

    __tablename__ = "case_quote"
    __table_args__ = (Index("ix_case_quote_case", "case_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("purchase_case.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(24))  # 例：Q-0512-01
    supplier_code: Mapped[str | None] = mapped_column(ForeignKey("supplier.code"))
    status: Mapped[str] = mapped_column(String(16), default="active")
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("quote_document.id", ondelete="SET NULL")
    )
    provenance: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
