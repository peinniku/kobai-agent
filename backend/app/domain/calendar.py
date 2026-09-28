"""日本の営業日カレンダー（土日・祝日・年末年始を休みとする）。"""

from __future__ import annotations

from datetime import date, timedelta
from functools import cache

import holidays


@cache
def _jp_holidays(year: int) -> frozenset[date]:
    days = set(holidays.Japan(years=year).keys())
    # 年末年始（12/29〜1/3）は多くの企業で休業
    days |= {date(year, 12, d) for d in (29, 30, 31)}
    days |= {date(year, 1, d) for d in (1, 2, 3)}
    return frozenset(days)


def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in _jp_holidays(d.year)


def add_business_days(d: date, n: int) -> date:
    """d から n 営業日後（n>=0）。d 自身は数えない。"""
    if n < 0:
        raise ValueError("n must be >= 0")
    cur = d
    while n > 0:
        cur += timedelta(days=1)
        if is_business_day(cur):
            n -= 1
    return cur


def business_days_between(a: date, b: date) -> int:
    """a から b まで何営業日か（b が後なら正）。a の翌日から b までに含まれる営業日を数える。"""
    if a == b:
        return 0
    sign = 1 if b > a else -1
    lo, hi = (a, b) if b > a else (b, a)
    n, d = 0, lo
    while d < hi:
        d += timedelta(days=1)
        if is_business_day(d):
            n += 1
    return sign * n
