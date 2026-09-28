"""定型文の下書き（API が使えないときの代わり。docs/m4_application.md §3.5）。

事実の一覧と必要な理由の一覧だけから、決まった形の文を組み立てる。検証は同じようにかかる。
"""

from __future__ import annotations

from app.application.facts import FactSheet, short_name
from app.application.verify import ApplicationBody
from app.domain.rules import RequiredReason

# 選定の対象にならない不適合（非選定理由として、その事実をそのまま書く）
HARD_RULES = {"R-A5", "R-B1", "R-B2", "R-B7", "R-B8"}
# 人の判断が要る理由は、定型文では書かずに記入欄を残す（検証で止まる）
PLACEHOLDER = "【理由を書いてください】"


def _cite(sheet: FactSheet, *keys: str) -> str:
    return "".join(f"[[{f.id}]]" for k in keys if (f := sheet.by_key(k)))


def _clause(sheet: FactSheet, key: str) -> str:
    """事実の文を、本文の中で使える形（社名の前置きを外す）にして引用を付ける。"""
    f = sheet.by_key(key)
    if f is None:
        return ""
    text = f.text.split("：", 1)[-1] if "：" in f.text else f.text
    return f"{text}[[{f.id}]]"


def template_draft(sheet: FactSheet, required: list[RequiredReason]) -> ApplicationBody:
    chosen = sheet.chosen
    if chosen is None:
        return ApplicationBody()
    name = short_name(sheet.suppliers[chosen])
    priority = "納期" if sheet.priority == "delivery" else "総調達コスト"
    sel = [f"依頼の優先条件は{priority}である{_cite(sheet, 'priority')}。"]
    if (f := sheet.by_key("chosen.total")) is not None:
        sel.append(f"{name}の{f.text.split('の', 1)[-1]}[[{f.id}]]。")
    if (f := sheet.by_key("chosen.arrival")) is not None:
        sel.append(f"{f.text.split('の', 1)[-1]}[[{f.id}]]。")
    if (f := sheet.by_key("chosen.supplier")) is not None:
        sel.append(f"取引先は{f.text.split('：', 1)[-1]}である[[{f.id}]]。")
    if (f := sheet.by_key("chosen.budget")) is not None:
        sel.append(f"{f.text}[[{f.id}]]。")

    non: dict[str, str] = {}
    for qid, full in sheet.suppliers.items():
        if qid == chosen:
            continue
        n = short_name(full)
        # 選定の対象にならない不適合（予算超過・取引停止・評価基準未満・期限切れ・条件を満たせない）
        hard = [
            f for f in sheet.facts
            if f.quote_id == qid and f.key.split(".")[-1] in HARD_RULES and "（第" in f.text
        ]  # fmt: skip
        if hard:
            why = "、".join(f"{f.text.split('：', 1)[-1].split('（第')[0]}[[{f.id}]]" for f in hard)
            non[qid] = f"{n}は{why}ため、選定の対象としなかった。"
            continue
        cost = sheet.by_key(f"{qid}.vs_chosen.total")
        late = sheet.by_key(f"{qid}.vs_chosen.arrival")
        if cost and "安い" in cost.text and late and "遅い" in late.text:
            amount = cost.text.split("より ", 1)[-1].replace(" 安い", "")
            days = late.text.split("より ", 1)[-1]
            non[qid] = (
                f"{n}は選定先より {amount} 安い[[{cost.id}]]が、着荷が {days}[[{late.id}]]ため、"
                "依頼の優先条件に照らして選定しなかった。"
            )
        elif cost and "高い" in cost.text:
            non[qid] = f"{n}は{cost.text.split('は', 1)[-1]}[[{cost.id}]]ため、選定しなかった。"
        else:
            non[qid] = f"{n}は条件が選定先に及ばないため、選定しなかった。"

    special: dict[str, str] = {}
    for r in required:
        if r.code == "A13-3":
            special[r.code] = (
                f"{_clause(sheet, 'cheapest')}。依頼の優先条件は{priority}であり{_cite(sheet, 'priority')}、"
                f"{name}を選定した{_cite(sheet, 'chosen.arrival')}。"
            )
        elif r.code == "A10":
            special[r.code] = (
                f"{_clause(sheet, 'chosen.R-B2')}。{PLACEHOLDER}調達部長の承認を得て選定する。"
            )
        elif r.code == "A11":
            special[r.code] = (
                f"{_clause(sheet, 'chosen.R-B3')}。{PLACEHOLDER}依頼部門の了承を得て選定する。"
            )
        elif r.code == "A14":
            special[r.code] = f"{_clause(sheet, 'chosen.R-B4')}。{PLACEHOLDER}"
        elif r.code == "A7-2":
            special[r.code] = f"{_clause(sheet, 'case.R-A2')}。{PLACEHOLDER}"
    return ApplicationBody(
        selection_reason="".join(sel), non_selection=non, special_reasons=special
    )
