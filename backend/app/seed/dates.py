"""基準日の世界の日付を、デモを動かす日の世界へ写す。

営業日の数で写すので、
- 営業日だった日付は必ず営業日に写る（祝日やゲートに当たらない）
- 日付の前後関係は保たれる（判定結果が変わらない）
- 「出荷日の 2 営業日後」のような営業日の距離もそのまま保たれる
暦日の距離は少し伸び縮みする（例：30 日 → 28〜32 日）。
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, timedelta

from app.domain.calendar import is_business_day

SPAN = timedelta(days=1200)


def _business_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if is_business_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _last_business_day_on_or_before(d: date) -> date:
    while not is_business_day(d):
        d -= timedelta(days=1)
    return d


class DateMapper:
    def __init__(self, anchor: date, today: date) -> None:
        self.anchor = anchor
        self.target = _last_business_day_on_or_before(today)
        self._src = _business_days(anchor - SPAN, anchor + SPAN)
        self._dst = _business_days(
            self.target - SPAN - timedelta(days=60), self.target + SPAN + timedelta(days=60)
        )
        self._src_index = {d: i for i, d in enumerate(self._src)}
        self._src_anchor = self._src_index[_last_business_day_on_or_before(anchor)]
        self._dst_anchor = self._dst.index(self.target)

    def __call__(self, d: date) -> date:
        i = bisect_right(self._src, d) - 1  # d 以前で最後の営業日
        prev = self._src[i]
        mapped = self._dst[self._dst_anchor + (i - self._src_anchor)]
        if prev == d:
            return mapped
        # 休日の日付：直前の営業日からの暦日数を保つが、次の営業日を越えない
        nxt = self._dst[self._dst_anchor + (i - self._src_anchor) + 1]
        return min(mapped + (d - prev), nxt - timedelta(days=1))

    def back(self, d: date) -> date:
        """デモの日付を基準日の世界へ戻す（__call__ の逆。休日は直前の営業日からの日数を保つ）。"""
        i = bisect_right(self._dst, d) - 1
        prev = self._dst[i]
        src = self._src[self._src_anchor + (i - self._dst_anchor)]
        if prev == d:
            return src
        nxt = self._src[self._src_anchor + (i - self._dst_anchor) + 1]
        return min(src + (d - prev), nxt - timedelta(days=1))

    @property
    def offset_days(self) -> int:
        """基準日そのものが何日動いたか（表示用）。"""
        return (self(self.anchor) - self.anchor).days
