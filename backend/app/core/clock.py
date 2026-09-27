"""業務上の「今日」。テストとデモで固定できるよう、date.today() を直接呼ばない。"""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.core.config import get_settings

TOKYO = ZoneInfo("Asia/Tokyo")


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    fixed = get_settings().fixed_today
    return fixed if fixed is not None else datetime.now(TOKYO).date()
