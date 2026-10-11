"""作業時間の実測に使う案件を作る（docs/m7_evaluation.md §5.2）。

  uv run python -m app.seed.measure --buyer kitamura --sets 2

型（domain/measure/T1〜T3.yaml）から、受付の状態の新しい案件を作る。案件番号は REQ-2026-77{型}{連番}。
日付はシードと同じずらし方でデモの日付へ写す（仕入先シミュレータの見積と日付がそろう）。
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import timedelta

import yaml
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.domain.schema import CaseFile
from app.models import AppMeta, Case, CaseEvent, CaseRequirement, User
from app.seed.dates import DateMapper
from app.seed.run import _at  # pyright: ignore[reportPrivateUsage]


async def create(buyer: str, sets: int) -> list[str]:
    root = get_settings().domain_dir / "measure"
    templates = {
        t: CaseFile.model_validate(
            yaml.safe_load((root / f"T{t}.yaml").read_text(encoding="utf-8"))
        )
        for t in (1, 2, 3)
    }
    made: list[str] = []
    async with get_sessionmaker()() as db:
        meta = await db.get(AppMeta, "demo")
        assert meta is not None, "先にシードしてください"
        anchor = templates[1].expected.judge_date
        d = DateMapper(anchor, anchor + timedelta(days=int(meta.value["shift_days"])))
        users = {u.login: u for u in (await db.scalars(select(User))).all()}
        if buyer not in users or users[buyer].role != "buyer":
            raise SystemExit(f"{buyer} は購買担当ではありません")
        existing = set(
            (await db.scalars(select(Case.case_no).where(Case.case_no.like("REQ-2026-77%")))).all()
        )
        for t, tpl in templates.items():
            n = 0
            for _ in range(sets):
                while f"REQ-2026-77{t}{n}" in existing:
                    n += 1
                if n > 9:
                    raise SystemExit(f"型 T{t} の番号を使い切りました（10 件まで）")
                no = f"REQ-2026-77{t}{n}"
                existing.add(no)
                r = tpl.request
                case = Case(
                    case_no=no, title=tpl.title, status="received", department_code=tpl.department,
                    requester_id=users[tpl.requester].id, buyer_id=users[buyer].id,
                    created_on=d(tpl.created_on), product_code=r.product, category_code=r.category,
                    quantity=r.quantity, unit=r.unit, desired_date=d(r.desired_date),
                    delivery_location=r.delivery_location, budget_account=r.budget_account,
                    budget_amount=r.budget_amount, estimated_unit_price=r.estimated_unit_price,
                    priorities=list(r.priorities), note=r.note, is_demo_fixture=True,
                    requirements=[CaseRequirement(key=x.id, text=x.text, position=i)
                                  for i, x in enumerate(r.requirements)],
                )  # fmt: skip
                db.add(case)
                await db.flush()
                db.add_all([
                    CaseEvent(case_id=case.id, at=_at(d(tpl.created_on), 9), actor_id=users[tpl.requester].id,
                              type="case.requested", data={}),
                    CaseEvent(case_id=case.id, actor_id=users["okada"].id, type="case.assigned",
                              data={"buyer": buyer}),
                ])  # fmt: skip
                made.append(no)
        await db.commit()
    return made


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--buyer", default="kitamura")
    ap.add_argument("--sets", type=int, default=2, help="型ごとに作る件数")
    a = ap.parse_args()
    made = asyncio.run(create(a.buyer, a.sets))
    print(f"実測用の案件を作りました（担当 {a.buyer}）：{', '.join(made)}")


if __name__ == "__main__":
    main()
