"""背景案件（docs/m6_operations.md §4）：数・状態・決裁の記録が揃っていて、基準案件に影響しない。"""

from __future__ import annotations

from collections import Counter

from httpx import AsyncClient
from sqlalchemy import func, select

from app.core.db import get_sessionmaker
from app.domain.loader import load_world
from app.models import Application, ApprovalStep, Case, CaseEvent, Rfq
from app.seed.background import SPECS, check_specs
from tests.api.conftest import login


def test_specs_avoid_base_cases() -> None:
    check_specs(load_world(), SPECS)


async def test_background_cases_are_complete(client: AsyncClient) -> None:
    async with get_sessionmaker()() as db:
        bg = (await db.scalars(select(Case).where(Case.is_demo_fixture.is_(False)))).all()
        assert len(bg) == len(SPECS) == 26
        assert Counter(c.status for c in bg) == {
            "approved": 21, "pending_approval": 2, "received": 2, "collecting": 1,
        }  # fmt: skip
        for c in bg:
            if c.status != "approved":
                continue
            app = await db.scalar(select(Application).where(Application.case_id == c.id))
            assert (
                app is not None
                and app.status == "approved"
                and app.quote_key == c.selected_quote_key
            )
            steps = (
                await db.scalars(select(ApprovalStep).where(ApprovalStep.application_id == app.id))
            ).all()
            assert [s.result for s in steps if s.result == "approved"] == ["approved"] * len(
                app.route
            )
        returned = await db.scalar(
            select(func.count(func.distinct(CaseEvent.case_id))).where(
                CaseEvent.type == "approval.returned"
            )
        )
        assert returned == 3
        collecting = next(c for c in bg if c.status == "collecting")
        rfqs = (await db.scalars(select(Rfq).where(Rfq.case_id == collecting.id))).all()
        assert rfqs and all(r.due_on < collecting.desired_date for r in rfqs)

    # 承認済みの背景案件も、承認した日の判定で推薦＝選んだ見積になる
    h = await login(client, "mizuno")
    one = next(c for c in bg if c.status == "approved")
    ev = (await client.get(f"/api/cases/{one.case_no}/evaluation", headers=h)).json()
    assert ev["recommendation"]["quote_id"] == one.selected_quote_key


async def test_approved_cases_keep_their_selection_months_later(
    client: AsyncClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """決裁済みの案件は、何か月たっても決裁した日の判定で見せる（有効期限切れで選定が消えない）。"""
    from datetime import date

    from app.core import clock

    monkeypatch.setattr(clock, "today", lambda: date(2027, 4, 1))
    h = await login(client, "mori")
    async with get_sessionmaker()() as db:
        nos = (await db.scalars(select(Case.case_no).where(Case.status == "approved"))).all()
    for no in nos:
        a = (await client.get(f"/api/cases/{no}/application", headers=h)).json()
        assert a["selection"]["quote_id"], no
        version = a["submitted"] or a["current"]  # 基準案件の決裁済み（0533）は申請書の版を持たない
        assert version is None or not version["open_blocks"], no
