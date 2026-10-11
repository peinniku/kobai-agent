"""誰に何を知らせるか（docs/m6_operations.md §3.3）。

案件の出来事 1 件から、受け取る人ごとの通知（種類・文・調子）を作る。純粋な関数にしておき、
出来事を書くトランザクションのフック（hook.py）から呼ぶ。自分の操作は自分に知らせない。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

TIER = {"T1": "購買課長", "T2": "調達部長", "T3": "管理本部長", "T4": "取締役"}

Tone = str  # action（あなたの番）/ done（終わった）/ warn（困ったこと）/ info


@dataclass(frozen=True)
class CaseFacts:
    """通知の宛先と文に要る案件の事実。"""

    case_no: str
    title: str
    buyer_id: int | None
    requester_id: int


@dataclass(frozen=True)
class Note:
    user_id: int
    tone: Tone
    text: str


def _yen(n: Any) -> str:
    try:
        return f"{int(n):,} 円"
    except (TypeError, ValueError):
        return ""


def _short(name: str) -> str:
    for s in ("株式会社", "合同会社", "有限会社"):
        name = name.replace(s, "")
    return name.strip()


def notes_for(type_: str, data: dict[str, Any], actor_id: int | None, c: CaseFacts) -> list[Note]:
    buyer = c.buyer_id
    out: list[Note] = []

    def to(user: int | None, tone: Tone, text: str) -> None:
        if user is not None and user != actor_id and all(n.user_id != user for n in out):
            out.append(Note(user, tone, text))

    match type_:
        case "case.assigned":
            to(buyer, "action", f"新しい案件が割り当てられました：{c.title}")
        case "quote.read":
            who = _short(str(data.get("supplier_name") or "")) or "仕入先"
            if data.get("ok"):
                to(buyer, "action", f"{who}の見積を読み取りました。値を確かめてください")
            else:
                to(buyer, "warn", "自動で読めなかった見積があります。原本を見ながら入れてください")
        case "rfq.overdue":
            who = _short(str(data.get("supplier_name") or "仕入先"))
            to(buyer, "warn", f"{who}から見積の回答がありません（期限 {data.get('due', '')}）")
        case "inquiry.answered":
            got = list(data.get("applied") or [])
            if got and not data.get("unclear"):
                to(buyer, "done", f"照会の回答で{'・'.join(got)}を補いました")
            else:
                to(buyer, "warn", "照会の回答に読めない項目があります。回答を確かめてください")
        case "application.submitted":
            to(data.get("approver"), "action",
               f"承認の依頼：{c.title}（{_yen(data.get('amount'))}）")  # fmt: skip
        case "approval.step_approved":
            who = TIER.get(str(data.get("tier")), "決裁者")
            nxt = TIER.get(str(data.get("next")), "次の決裁者")
            to(data.get("next_approver"), "action", f"承認の依頼：{c.title}（{who}が承認済み）")
            to(buyer, "info", f"{who}が承認し、{nxt}へ回りました：{c.title}")
        case "approval.returned":
            who = TIER.get(str(data.get("tier")), "決裁者")
            to(buyer, "warn", f"{who}が差し戻しました：「{data.get('comment', '')}」")
        case "approval.approved":
            to(buyer, "done", f"承認されました：{c.title}（{_yen(data.get('amount'))}）")
            to(c.requester_id, "done", f"依頼が承認されました：{c.title}")
        case "application.withdrawn":
            to(data.get("approver"), "info", f"承認待ちだった申請が取り下げられました：{c.title}")
        case "master.changed":
            lines = list(data.get("lines") or [])
            to(buyer, "info", f"マスタの変更で判定が変わりました：{lines[0] if lines else c.title}"
               + (f" ほか {len(lines) - 1} 件" if len(lines) > 1 else ""))  # fmt: skip
        case t if t.startswith("admin."):
            to(
                buyer,
                "info",
                f"管理者が案件を直しました：{data.get('label', '')}（{data.get('reason', '')}）",
            )
    return out
