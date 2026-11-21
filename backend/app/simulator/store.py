"""仕入先シミュレータの状態：届いた依頼・照会、仕入先ごとのモード、案件ごとのシナリオ。

仕入先の側の記録なので、購買のデータベースとは分けて JSON ファイルに置く（デモ用の小さな状態）。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

Status = Literal["scheduled", "waiting", "replied", "declined"]


@dataclass
class Item:
    id: int
    mailpit_id: str
    message_id: str
    received_at: str
    supplier: str
    case_no: str | None
    kind: str  # rfq / inquiry / other
    from_name: str
    from_addr: str
    subject: str
    body: str
    status: Status
    reply_at: str | None = None  # 自動で返す時刻（scheduled のとき）
    reply_note: str = ""  # 何を返したか
    replied_at: str | None = None
    by: str | None = None  # auto / manual


@dataclass
class State:
    modes: dict[str, str] = field(default_factory=dict)  # 仕入先 → auto / manual（既定 auto）
    scenarios: dict[str, str] = field(default_factory=dict)  # 案件 → シナリオ名（既定 default）
    items: list[Item] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)  # 取り込んだ Mailpit の ID
    next_id: int = 1
    seeded_at: str | None = None  # 購買のデモデータをシードした時刻（変わったら記録を消す）

    def mode(self, supplier: str) -> str:
        return self.modes.get(supplier, "auto")

    def scenario(self, case_no: str | None) -> str:
        return self.scenarios.get(case_no or "", "default")

    def item(self, item_id: int) -> Item | None:
        return next((i for i in self.items if i.id == item_id), None)


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.state = self._load()

    def _load(self) -> State:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return State()
        items = [Item(**i) for i in raw.pop("items", [])]
        return State(**raw, items=items)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self.state), ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(self.path)

    def add(self, item: Item) -> Item:
        item.id = self.state.next_id
        self.state.next_id += 1
        self.state.items.append(item)
        return item


def iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")
