"""過去事例の検出（docs/domain/06_incidents.md）：判定だけでも、原本から（記録した読み取り）でも 9/9。"""

from __future__ import annotations

import asyncio

from app.domain.loader import load_world
from app.eval.incidents import run_pipeline, run_rules

WORLD = load_world()


def test_nine_incidents_are_reproduced() -> None:
    assert [(c.model_extra or {})["incident"] for c in WORLD.incidents] == [
        f"I-0{i}" for i in range(1, 10)
    ]
    assert not {c.case_no for c in WORLD.incidents} & {c.case_no for c in WORLD.cases}


def test_rules_stop_all_nine_before_submission() -> None:
    results = run_rules(WORLD)
    assert [r.incident for r in results if not r.detected] == [], [r.notes for r in results]


def test_from_originals_all_nine_are_stopped() -> None:
    results = asyncio.run(run_pipeline(WORLD, "replay", record=False))
    assert [r.incident for r in results if not r.detected] == [], [r.notes for r in results]


def test_detection_is_not_vacuous() -> None:
    """罠の見積を正しい値に差し替えると、検出の条件を満たさなくなる（条件が空振りしていない）。"""
    from app.eval.incidents import check, judge

    case = next(c for c in WORLD.incidents if (c.model_extra or {})["incident"] == "I-05")
    fixed = [
        q.model_copy(update={"valid_until": q.issued_on.replace(month=12)}) for q in case.quotes
    ]
    assert check(case, judge(WORLD, case, fixed))  # 期限切れでなければ R-B7 の検出は成り立たない
