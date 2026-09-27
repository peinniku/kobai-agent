"""domain/ の World から判定エンジンの入力を組み立てる（ゴールデンテストと評価で使う）。"""

from __future__ import annotations

from app.domain.loader import World
from app.domain.rules import CaseInput, RelatedCase, SupplierFacts
from app.domain.schema import CaseFile, Quote


def supplier_facts(world: World) -> dict[str, SupplierFacts]:
    return {
        s.code: SupplierFacts(
            code=s.code, name=s.name, status=s.status, categories=frozenset(s.categories),
            rank=s.rank, on_time_rate=s.on_time_rate,
        )
        for s in world.suppliers
    }  # fmt: skip


def related_cases(world: World) -> list[RelatedCase]:
    """決裁済みの案件（金額が確定しているもの）を分割発注の合算相手にする。"""
    return [
        RelatedCase(
            case_no=c.case_no, department=c.department, category=c.request.category,
            created_on=c.created_on, amount=c.approval.amount,
        )
        for c in world.cases
        if c.approval is not None
    ]  # fmt: skip


def case_input(world: World, case: CaseFile, quotes: list[Quote] | None = None) -> CaseInput:
    std = next(
        p.standard_unit_price for p in world.catalog.products if p.code == case.request.product
    )
    return CaseInput(
        case_no=case.case_no,
        department=case.department,
        created_on=case.created_on,
        request=case.request,
        quotes=list(case.quotes if quotes is None else quotes),
        suppliers=supplier_facts(world),
        standard_unit_price=std,
        approval_tiers=world.company.approval_tiers,
        related_cases=related_cases(world),
    )
