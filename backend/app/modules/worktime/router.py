"""作業時間の実測（docs/m7_evaluation.md §5）。

- POST /api/work-time          画面が、操作していた秒数を工程ごとに送る（中身は送らない）
- GET  /api/admin/work-time    案件ごと・工程ごとの集計と、As-Is（担当者の主観で 1 件 80 分）との比較
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core import clock
from app.models import Case, User, WorkTime
from app.modules.auth.deps import AdminUser, CurrentUser, Db

router = APIRouter(prefix="/api", tags=["work-time"])

Phase = Literal["rfq", "read", "compare", "write"]
# As-Is（01_company.md §4.1、担当者の主観）を、画面の工程にそろえたもの（分）
AS_IS: dict[str, int] = {"rfq": 8 + 15, "read": 12, "compare": 20 + 5, "write": 20}
LABEL = {
    "rfq": "依頼の読解・見積依頼",
    "read": "見積の読取・確認",
    "compare": "比較・規程確認・決定",
    "write": "理由文",
}
MAX_CHUNK = 120  # 1 回に送れる秒数（画面は 15 秒ごとに送る。長すぎる値は捨てる）


class WorkItem(BaseModel):
    case_no: str
    phase: Phase
    seconds: int = Field(ge=1, le=MAX_CHUNK)


class WorkIn(BaseModel):
    items: list[WorkItem] = Field(max_length=20)


@router.post("/work-time", status_code=status.HTTP_204_NO_CONTENT)
async def record(body: WorkIn, db: Db, user: CurrentUser) -> None:
    nos = {i.case_no for i in body.items}
    ids = dict((await db.execute(select(Case.case_no, Case.id).where(Case.case_no.in_(nos)))).all())
    today = clock.today()
    for i in body.items:
        if i.case_no not in ids:
            continue
        stmt = insert(WorkTime).values(user_id=user.id, case_id=ids[i.case_no], phase=i.phase, day=today,
                                       seconds=i.seconds)  # fmt: skip
        await db.execute(stmt.on_conflict_do_update(
            index_elements=["user_id", "case_id", "phase", "day"],
            set_={"seconds": WorkTime.seconds + stmt.excluded.seconds, "updated_at": clock.now()},
        ))  # fmt: skip
    await db.commit()


class CaseWorkOut(BaseModel):
    case_no: str
    title: str
    user: str
    status: str
    minutes: dict[str, float]  # 工程 → 分
    total: float


class WorkSummaryOut(BaseModel):
    phases: dict[str, str]  # 工程 → 名前
    as_is: dict[str, int]  # 工程 → As-Is の分
    cases: list[CaseWorkOut]
    median: dict[str, float]  # 工程 → 承認まで進んだ案件の中央値（分）


@router.get("/admin/work-time", response_model=WorkSummaryOut)
async def summary(db: Db, _: AdminUser, days: int = 60) -> WorkSummaryOut:
    rows = (
        await db.execute(
            select(WorkTime, Case, User).join(Case, Case.id == WorkTime.case_id)
            .join(User, User.id == WorkTime.user_id)
            .where(WorkTime.day >= clock.today() - timedelta(days=days))
        )
    ).all()  # fmt: skip
    by: dict[tuple[str, str], CaseWorkOut] = {}
    for w, c, u in rows:
        k = (c.case_no, u.name)
        cw = by.setdefault(k, CaseWorkOut(case_no=c.case_no, title=c.title, user=u.name, status=c.status,
                                          minutes={p: 0.0 for p in AS_IS}, total=0.0))  # fmt: skip
        cw.minutes[w.phase] = round(cw.minutes.get(w.phase, 0) + w.seconds / 60, 1)
    for cw in by.values():
        cw.total = round(sum(cw.minutes.values()), 1)
    # 中央値は、申請書を出すところまで進んだ案件だけで（途中の案件は時間が少なく出るため）
    done = [cw for cw in by.values() if cw.status in ("pending_approval", "approved")]

    def med(xs: list[float]) -> float:
        xs = sorted(xs)
        return (
            0.0
            if not xs
            else xs[len(xs) // 2]
            if len(xs) % 2
            else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2
        )

    median = {p: round(med([cw.minutes[p] for cw in done]), 1) for p in AS_IS}
    median["total"] = round(med([cw.total for cw in done]), 1)
    if days < 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "days は 1 以上")
    return WorkSummaryOut(phases=LABEL, as_is=AS_IS, cases=sorted(by.values(), key=lambda x: x.case_no),
                          median=median)  # fmt: skip
