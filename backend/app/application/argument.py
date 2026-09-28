"""論点メモ：選定の筋道をコードが組み立て、AI に渡す（docs/m4b_workspace.md §3.1）。

事実の一覧は「何が正しいか」、論点メモは「何をどの順で言えば決裁者が納得するか」。
AI はこのメモに沿って文章を書く。数字は事実の一覧にあるものだけ（検証は今までどおり）。
"""

from __future__ import annotations

from app.application.facts import FactSheet, short_name
from app.domain.rules import CaseEvaluation, RequiredReason

PRIORITY = {"delivery": "納期優先", "cost": "コスト優先"}


def build_argument(
    ev: CaseEvaluation, sheet: FactSheet, required: list[RequiredReason]
) -> list[str]:
    chosen_id = ev.chosen
    if not chosen_id or chosen_id not in ev.quotes:
        return []
    chosen = ev.quotes[chosen_id]
    rec = ev.recommendation
    pri = PRIORITY[rec.priority]
    name = short_name(sheet.suppliers[chosen_id])

    def ids(*keys: str) -> str:
        found = [f.id for k in keys if (f := sheet.by_key(k))]
        return f"（{'・'.join(found)}）" if found else ""

    out: list[str] = []
    recommended = chosen_id == rec.quote_id
    out.append(
        f"結論：{name}に発注する。"
        + ("システムの推薦と同じ" if recommended else "システムの推薦と異なる、担当者の選択")
        + ids("chosen.recommended", "chosen.not_recommended")
    )

    note = sheet.by_key("request.note")
    out.append(
        f"依頼の事情：{pri}{ids('priority')}。"
        + (
            f"依頼の補足（{note.id}）に書かれた事情を、優先条件の背景として 1 句で添える"
            if note
            else "依頼の補足はない"
        )
    )

    # 決め手：規程を満たす見積の中での位置
    valid = [
        q
        for q in ev.quotes.values()
        if (q.eligible or q.quote_id == chosen_id) and q.total is not None
    ]
    cheapest_total = min((q.total for q in valid if q.total is not None), default=None)
    arrivals = [q.arrival for q in valid if q.arrival]
    earliest = min(arrivals) if arrivals else None
    scope = "規程を満たす見積のうち" if chosen.eligible else "見積の中で"
    points = []
    if chosen.total is not None and chosen.total == cheapest_total and len(valid) > 1:
        points.append(f"{scope}総調達コストが最も低い{ids('chosen.total')}")
    if chosen.arrival and chosen.arrival == earliest and len(valid) > 1:
        points.append(f"{scope}最も早く着く{ids('chosen.arrival')}")
    points.append(f"予算内{ids('chosen.budget')}")
    if not any("早く着く" in p for p in points):
        points.append(f"希望納期に間に合う{ids('chosen.arrival')}")
    out.append(f"決め手（{pri}の順に）：" + "、".join(points))

    # 代償：最安を選ばないとき
    cheapest = sheet.by_key("cheapest")
    if cheapest and cheapest.quote_id:
        other = short_name(sheet.suppliers[cheapest.quote_id])
        later = sheet.by_key(f"{cheapest.quote_id}.vs_chosen.arrival")
        if "A13-3" in sheet.factual_reasons and later:
            out.append(
                f"代償：{other}の方が安い{ids('cheapest')}が、着荷が遅い（{later.id}）。"
                f"{pri}なので、差額を払って早く着く方をとる。差額の大きさ（率）にも触れる"
            )
        else:
            out.append(
                f"代償：{other}より高い{ids('cheapest')}。高い方を選ぶ理由は事実にない（担当者の判断）"
            )

    # 見かけと揃えた価格
    for qid in sheet.suppliers:
        f = sheet.by_key(f"{qid}.headline")
        if f:
            out.append(
                f"見かけの価格：{short_name(sheet.suppliers[qid])}は見積書の金額では安く見えるが、"
                f"揃えると高い（{f.id}）。比較の筋として選定理由か非選定理由で説明する"
            )

    # 注意点：選定先の要確認と、案件全体の確認
    if moq := sheet.by_key("chosen.order_quantity"):
        out.append(f"注意点：{moq.text}（{moq.id}）。余る分があることを 1 文で添える")
    for f in sheet.facts:
        if (
            f.key.startswith(("chosen.R-", "case.R-"))
            and f.key.split(".")[-1] not in _JUDGMENT_RULES
        ):
            out.append(f"注意点：{f.text}（{f.id}）。決裁者が知っておくべきこととして 1 文で添える")

    per = [f.id for f in sheet.facts if f.key.endswith(".per_needed")]
    if per:
        out.append(
            f"第14条の材料：依頼数量あたりの費用（{'・'.join(per)}）。ほかの見積の方が高ければ、単価超過でも選定先が割安である事実として第14条の欄で使う"
        )
    judge = [r.article for r in required if r.code not in sheet.factual_reasons]
    if judge:
        out.append(
            "担当者の判断が要る理由（"
            + "・".join(judge)
            + "）：担当者の補足・指示に理由があれば、日本語の申請書の文に直して論証に組み込む。なければ記入欄を残す"
        )
    return out


# 判断の要る理由の事実（それ自体は注意点として重ねて書かない）
_JUDGMENT_RULES = {"R-B2", "R-B3", "R-B4", "R-A2"}
