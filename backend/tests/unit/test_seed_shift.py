"""基準日の世界をデモ当日へ写すときに、判定に効く関係が壊れないこと。"""

from __future__ import annotations

import itertools
from datetime import date, timedelta

import pytest

from app.domain.calendar import add_business_days, is_business_day
from app.domain.loader import World, load_world
from app.seed.dates import DateMapper
from app.seed.run import _fixture_business_dates


@pytest.fixture(scope="module")
def world() -> World:
    return load_world()


def test_identity_on_anchor(world: World) -> None:
    m = DateMapper(world.company.anchor, world.company.anchor)
    for c in world.cases:
        assert m(c.created_on) == c.created_on
        assert m(c.request.desired_date) == c.request.desired_date


def _all_dates(world: World) -> list[date]:
    out = list(_fixture_business_dates(world))
    for c in world.cases:
        out += [q.valid_until for q in c.quotes if q.valid_until]
    out.append(world.company.anchor)
    return sorted(set(out))


@pytest.mark.parametrize(
    "today",
    [date(2026, 12, 28), date(2027, 1, 4), date(2027, 5, 3), date(2027, 8, 14), date(2026, 9, 27)],
)
def test_properties_hold_any_day(world: World, today: date) -> None:
    m = DateMapper(world.company.anchor, today)
    # 業務日付は営業日のまま
    for x in _fixture_business_dates(world):
        assert is_business_day(m(x)), (today, x)
    # 前後関係が保たれる（等しいものは等しいまま）
    xs = _all_dates(world)
    for a, b in itertools.pairwise(xs):
        assert m(a) < m(b), (today, a, b)
    # 出荷日 +2 営業日の関係
    x = date(2026, 10, 14)
    assert m(add_business_days(x, 2)) == add_business_days(m(x), 2)
    # 分割発注の 30 日窓：0533 と 0536 の起票差は 30 日以内のまま
    gap = m(world.case("REQ-2026-0536").created_on) - m(world.case("REQ-2026-0533").created_on)
    assert gap <= timedelta(days=30)
    # デモの「今日」は基準日の写し以降
    assert m(world.company.anchor) <= today
