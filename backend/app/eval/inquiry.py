"""照会の回答の読み取りの評価（docs/m5_mail.md §10）。

REQ-2026-0525 のシナリオ（既定・送料が高い・納期が遅い）の回答と、言い回しを変えた回答
（日付の書き方、税込・税抜、送料無料、「別途」「確認中」、英語、必須条件）で、
読んだ値と「読めない（人へ）」の判断が正しいかを見る。

  uv run python -m app.eval.inquiry              # 記録済みの応答（replay）で
  uv run python -m app.eval.inquiry --mode live --record   # 実際に呼んで domain/replays に記録
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.config import get_settings
from app.llm.service import LLMService, MemoryCallStore
from app.mail import transport
from app.mail.inquiry import read_text
from app.mail.intake import body_of, parse
from app.simulator import replies

CASE = "REQ-2026-0525"
ASKED_ON = date(2026, 10, 1)  # 基準日（照会した日）


@dataclass(frozen=True)
class Scenario:
    id: str
    supplier: str
    fields: list[str]
    answer: str | None  # None ならシミュレータのシナリオの文（scenario_of）
    scenario: str | None
    expected: dict[str, Any]  # 項目 → 値（None は「読めない」）


S109, S114 = "SUP-109", "SUP-114"
SCENARIOS = [
    Scenario("default-delivery", S109, ["delivery"], None, "default",
             {"delivery": {"kind": "arrival", "date": "2026-10-09"}}),
    Scenario("default-shipping", S114, ["shipping"], None, "default",
             {"shipping": {"mode": "separate", "amount": 6600}}),
    Scenario("flips-shipping", S114, ["shipping"], None, "shipping_flips",
             {"shipping": {"mode": "separate", "amount": 9000}}),
    Scenario("late-delivery", S109, ["delivery"], None, "late_delivery",
             {"delivery": {"kind": "arrival", "date": "2026-10-20"}}),
    Scenario("slash-date", S109, ["delivery"], "10/9（金）着で手配いたします。", None,
             {"delivery": {"kind": "arrival", "date": "2026-10-09"}}),
    Scenario("shipment-date", S109, ["delivery"], "10月7日に出荷いたします。", None,
             {"delivery": {"kind": "shipment", "date": "2026-10-07"}}),
    Scenario("pending-delivery", S109, ["delivery"],
             "納期につきましてはメーカーに確認中のため、改めてご連絡いたします。", None,
             {"delivery": None}),
    Scenario("tax-included", S114, ["shipping"], "送料は税込7,260円となります。", None,
             {"shipping": {"mode": "separate", "amount": 6600}}),
    Scenario("free-shipping", S114, ["shipping"], "本件は送料無料でお届けいたします。", None,
             {"shipping": {"mode": "included"}}),
    Scenario("separate-consult", S114, ["shipping"], "送料は別途ご相談とさせてください。", None,
             {"shipping": None}),
    Scenario("english-shipping", S114, ["shipping"],
             "Shipping will be JPY 6,600 (excluding tax).", None,
             {"shipping": {"mode": "separate", "amount": 6600}}),
    Scenario("two-fields", S109, ["delivery", "requirements.powder"],
             "10月9日着でお届け可能です。\nまた、ご指定のパウダーフリー品で対応いたします。", None,
             {"delivery": {"kind": "arrival", "date": "2026-10-09"}, "requirements.powder": "base"}),
]  # fmt: skip


def answer_body(sc: Scenario) -> str:
    """購買担当に届く回答の本文（シミュレータが書く形と同じ）。"""
    w = replies.world()
    inc = replies.incoming_of(
        transport.build(
            transport.Outgoing(
                from_name="北村 蓮（朝凪精密工業株式会社）", from_addr="kitamura@asanagi-seimitsu.example.jp",
                to_name="", to_addr=w.supplier(sc.supplier).contact.email,
                subject=f"[{CASE}] お見積書についてのお問い合わせ", body="…", case_no=CASE, kind="inquiry",
            ),
            "asanagi-seimitsu.example.jp",
        )
    )  # fmt: skip
    s = w.supplier(sc.supplier)
    r = replies.inquiry_reply(inc, s, sc.scenario or "default", lambda d: d)
    if sc.answer is not None:
        r.body = r.body.replace(r.note, sc.answer)
    return body_of(parse(replies.build(inc, s, r).as_bytes()))


async def run(mode: str, record: bool, model: str | None) -> dict[str, Any]:
    settings = get_settings()
    if model:
        settings = settings.model_copy(update={"llm_model_extract": model})
    llm = LLMService(settings, MemoryCallStore())
    rows = []
    for sc in SCENARIOS:
        body = answer_body(sc)
        readings = await read_text(
            llm,
            settings,
            sc.fields,
            body,
            ASKED_ON,
            mode=mode,  # type: ignore[arg-type]
            record={"case": CASE, "scenario": sc.id} if record else None,
        )
        got = {r.field: (r.value if r.status == "answered" else None) for r in readings}
        ok = got == sc.expected
        rows.append({"id": sc.id, "ok": ok, "got": got, "expected": sc.expected,
                     "why": {r.field: r.why for r in readings if r.why}})  # fmt: skip
    return {"model": settings.llm_model_extract, "passed": sum(r["ok"] for r in rows),
            "total": len(rows), "rows": rows}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="replay", choices=["replay", "auto", "live"])
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--model")
    a = ap.parse_args()
    out = asyncio.run(run(a.mode, a.record, a.model))
    if a.mode != "replay":
        from app.eval.extraction import RUNS

        d = RUNS / "inquiry"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{out['model']}.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=1, default=str) + "\n", "utf-8"
        )
    for r in out["rows"]:
        mark = "✓" if r["ok"] else "✗"
        print(f"{mark} {r['id']:<18} {json.dumps(r['got'], ensure_ascii=False)}"
              + ("" if r["ok"] else f"  期待 {json.dumps(r['expected'], ensure_ascii=False)} {r['why']}"))  # fmt: skip
    print(f"{out['model']}: {out['passed']}/{out['total']}")


if __name__ == "__main__":
    main()
