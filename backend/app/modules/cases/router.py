"""案件の参照 API（M1 は読み取りだけ。状態遷移と操作は M4）。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import Select, or_, select

from app.models import Case, CaseEvent, User
from app.modules.auth.deps import CurrentUser, Db

router = APIRouter(prefix="/api/cases", tags=["cases"])

# 案件の状態（M4 で状態遷移を実装するときもこの語彙を使う）
STATUS_LABELS: dict[str, str] = {
    "received": "受付",
    "collecting": "見積回収中",
    "comparing": "確認・比較中",
    "inquiring": "仕入先照会中",
    "drafting": "申請書作成中",
    "pending_approval": "承認待ち",
    "returned": "差し戻し",
    "approved": "承認済み",
    "withdrawn": "取下げ",
    "out_of_scope": "対象外",
}


class PersonRef(BaseModel):
    id: int
    name: str
    title: str


class RequirementOut(BaseModel):
    key: str
    text: str


class CaseSummaryOut(BaseModel):
    case_no: str
    title: str
    status: str
    status_label: str
    department_name: str
    requester: PersonRef
    buyer: PersonRef | None
    created_on: date
    desired_date: date
    quantity: int
    unit: str
    budget_amount: int


class EventOut(BaseModel):
    at: datetime
    type: str
    actor: PersonRef | None
    data: dict[str, Any]


class CaseDetailOut(CaseSummaryOut):
    product_code: str
    product_name: str
    category_code: str
    delivery_location: str
    budget_account: str
    estimated_unit_price: int
    priorities: list[str]
    note: str | None
    requirements: list[RequirementOut]
    events: list[EventOut]
    version: int


def _person(u: User | None) -> PersonRef | None:
    return PersonRef(id=u.id, name=u.name, title=u.title) if u else None


def _summary(c: Case) -> dict[str, Any]:
    return dict(
        case_no=c.case_no, title=c.title, status=c.status,
        status_label=STATUS_LABELS.get(c.status, c.status),
        department_name=c.department.name, requester=_person(c.requester), buyer=_person(c.buyer),
        created_on=c.created_on, desired_date=c.desired_date, quantity=c.quantity, unit=c.unit,
        budget_amount=c.budget_amount,
    )  # fmt: skip


def visible_cases(user: User) -> Select[Case]:
    """依頼者は自部門の案件だけを見られる。それ以外のロールは全件。"""
    q = select(Case)
    if user.role == "requester":
        return q.where(Case.department_code == user.department_code)
    return q


@router.get("", response_model=list[CaseSummaryOut])
async def list_cases(
    db: Db,
    user: CurrentUser,
    status_: Annotated[list[str] | None, Query(alias="status")] = None,
    q: str | None = None,
) -> list[CaseSummaryOut]:
    stmt = visible_cases(user).order_by(Case.desired_date, Case.case_no)
    if status_:
        stmt = stmt.where(Case.status.in_(status_))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Case.case_no.ilike(like), Case.title.ilike(like)))
    rows = await db.scalars(stmt)
    return [CaseSummaryOut(**_summary(c)) for c in rows.unique()]


@router.get("/{case_no}", response_model=CaseDetailOut)
async def get_case(case_no: str, db: Db, user: CurrentUser) -> CaseDetailOut:
    c = await db.scalar(visible_cases(user).where(Case.case_no == case_no))
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    events = await db.scalars(
        select(CaseEvent).where(CaseEvent.case_id == c.id).order_by(CaseEvent.at, CaseEvent.id)
    )
    return CaseDetailOut(
        **_summary(c),
        product_code=c.product_code, product_name=c.product.name, category_code=c.category_code,
        delivery_location=c.delivery_location, budget_account=c.budget_account,
        estimated_unit_price=c.estimated_unit_price, priorities=c.priorities, note=c.note,
        requirements=[RequirementOut(key=r.key, text=r.text) for r in c.requirements],
        events=[EventOut(at=e.at, type=e.type, actor=_person(e.actor), data=e.data) for e in events],
        version=c.version,
    )  # fmt: skip
