"""費用の推定。単価は pricing.yaml（公式の価格表を見て更新する）。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from app.llm.types import Usage

_FILE = Path(__file__).with_name("pricing.yaml")


@dataclass(frozen=True)
class Price:
    input_per_mtok: float  # ドル／100 万トークン
    output_per_mtok: float
    checked_on: str | None  # 公式の価格表で確かめた日。None なら仮の値


@cache
def _table() -> dict[str, Price]:
    raw = yaml.safe_load(_FILE.read_text(encoding="utf-8"))["models"]
    return {
        name: Price(v["input"], v["output"], str(v["checked_on"]) if v.get("checked_on") else None)
        for name, v in raw.items()
    }


def price_of(model: str) -> Price | None:
    table = _table()
    if model in table:
        return table[model]
    # 版付きの名前（例：claude-haiku-4-5-20251001）は、前方一致で一番長いものを使う
    hits = [k for k in table if model.startswith(k)]
    return table[max(hits, key=len)] if hits else None


def estimate_jpy(model: str, usage: Usage, usd_jpy: float) -> float | None:
    p = price_of(model)
    if p is None:
        return None
    usd = (
        usage.input_tokens / 1e6 * p.input_per_mtok + usage.output_tokens / 1e6 * p.output_per_mtok
    )
    return round(usd * usd_jpy, 4)
