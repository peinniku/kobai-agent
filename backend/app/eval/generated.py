"""生成した見積で、抽出 → 判定 → 推薦を通す（docs/m7_evaluation.md §3.1）。

原本の生成器（M1）で 100 通の見積を作る。値は乱数で変え（種は固定）、正解は生成の元データそのもの。
形式の割合は前年度の実績（01_company.md §4.3）に合わせる。原本はリポジトリに入れず、毎回作る。

  uv run python -m app.eval.generated --oracle          # 理想の読み取り手（生成器と採点の確かめ）
  uv run python -m app.eval.generated --mode live --record --out gen-lite
  uv run python -m app.eval.generated                   # 記録済みの応答で
  uv run python -m app.eval.generated --limit 10        # CI：最初の 10 通だけ
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from app.domain.calendar import add_business_days, is_business_day
from app.domain.loader import World, load_world
from app.domain.rules import evaluate
from app.domain.schema import CaseFile, Expected, Quote
from app.domain.world_input import case_input
from app.eval import extraction

SEED = 20261012
JUDGE = date(2026, 10, 1)
TOTAL = 100

# 前年度の 200 通の内訳（Excel 62・PDF 55・スキャン 21・メール 38・Word 12・CSV 7・その他 5）を 100 通に
FORMATS = (["xlsx"] * 31 + ["pdf"] * 28 + ["scan_jpg"] * 6 + ["scan_pdf"] * 4 + ["mail_body"] * 13
           + ["mail_body_en"] * 6 + ["docx"] * 6 + ["csv_sjis"] * 4 + ["html"] * 2)  # fmt: skip

# 必須条件を満たすなら、見積の明細にその旨を書く（書いていなければ、読み手は「不明」としか言えない）
REQUIREMENT_EN = {
    "warranty": "3-year manufacturer warranty", "genuine": "genuine (OEM) product",
    "setup": "assembly and installation included", "green": "Green Purchasing Act compliant",
    "jis": "JIS certified", "domestic": "made by a Japanese manufacturer",
}  # fmt: skip
REQUIREMENT = {
    "IT-PC": ("warranty", "メーカー保証 3 年", "延長保証（3年）"),
    "IT-PER": ("warranty", "メーカー保証 3 年", "延長保証（3年）"),
    "OA": ("genuine", "メーカー純正品", None),
    "FUR": ("setup", "組立・設置込み", "組立設置費"),
    "OFS": ("green", "グリーン購入法適合品", None),
    "PKG": ("jis", "JIS 規格品", None),
    "PPE": ("jis", "JIS 規格適合品", None),
    "TOOL": ("domestic", "国内メーカー品", None),
}
DEPT = {"IT-PC": "D-IS", "IT-PER": "D-AC", "OA": "D-GA", "FUR": "D-GA", "OFS": "D-AC",
        "PKG": "D-PC", "PPE": "D-QA", "TOOL": "D-PC"}  # fmt: skip
REQUESTER = {
    "D-IS": "harada",
    "D-GA": "koike",
    "D-AC": "inoue",
    "D-PC": "sugimoto",
    "D-QA": "takano",
}


def _describe(name: str, name_en: str | None, rid: str, rtext: str, req: str, fmt: str) -> str:
    """明細の品名。本体で必須条件を満たすなら、その旨を添える。"""
    if fmt == "mail_body_en":
        base = name_en or name
        return f"{base} ({REQUIREMENT_EN[rid]})" if req == "base" else base
    return f"{name}（{rtext.replace(' ', '')}）" if req == "base" else name


def _back(d: date, n: int) -> date:
    """d から n 営業日前。"""
    while n > 0:
        d -= timedelta(days=1)
        if is_business_day(d):
            n -= 1
    return d


def _round(n: float) -> int:
    step = 100 if n >= 10_000 else 10 if n >= 1_000 else 1
    return max(step, round(n / step) * step)


def generate(world: World, total: int = TOTAL, seed: int = SEED) -> list[CaseFile]:
    rng = random.Random(seed)
    formats = FORMATS[:]
    rng.shuffle(formats)
    products = [p for p in world.catalog.products if p.standard_unit_price]
    active = [s for s in world.suppliers if s.status == "active"]
    cases: list[CaseFile] = []
    made = 0
    n = 0
    while made < total:
        n += 1
        p = rng.choice(products)
        cands = [s for s in active if p.category in s.categories]
        k = min(len(cands), rng.choice([2, 3, 3, 4]), total - made)
        if k < 1:
            continue
        std = p.standard_unit_price or 10_000
        qty = max(
            1,
            round(rng.choice([1, 2, 3, 5, 8, 10, 20, 50, 100]) * max(1, 30_000 / std) ** 0.5),
        )
        created = date(2026, 9, rng.randint(18, 28))
        desired = add_business_days(created, rng.randint(12, 30))
        rid, rtext, optname = REQUIREMENT[p.category]
        dept = DEPT[p.category]
        case_no = f"REQ-2026-{8000 + n:04d}"
        quotes = []
        for j, s in enumerate(rng.sample(cands, k), start=1):
            fmt = formats[made]
            made += 1
            unit = _round(std * rng.uniform(0.88, 1.12))
            issued = add_business_days(created, rng.randint(1, 4))
            r = rng.random()
            valid = (issued + timedelta(days=30) if r < 0.9 else
                     issued - timedelta(days=rng.randint(1, 5)) if r < 0.95 else None)  # fmt: skip
            r = rng.random()
            shipping: dict[str, Any] = (
                {"mode": "included"} if r < 0.45 else
                {"mode": "separate", "amount": rng.choice([550, 1100, 1650, 3300, 5500, 8800, 12000])} if r < 0.85 else
                {"mode": "free_over", "threshold": rng.choice([10_000, 30_000, 50_000])} if r < 0.95 else
                {"mode": "unspecified"}
            )  # fmt: skip
            r = rng.random()
            # 着荷は多くが希望納期の前、15% は遅れる。出荷日で書くなら、着荷の 2 営業日前
            when = (_back(desired, rng.randint(1, 10)) if rng.random() < 0.85
                    else add_business_days(desired, rng.randint(1, 4)))  # fmt: skip
            delivery: dict[str, Any] = (
                {"kind": "arrival", "date": when} if r < 0.6 else
                {"kind": "shipment", "date": _back(when, 2)} if r < 0.9 else
                {"kind": "unspecified", "text": "別途ご相談"}
            )  # fmt: skip
            amount = unit * qty
            req = "base"
            options = []
            r = rng.random()
            if optname and r < 0.2:
                options = [
                    {
                        "id": "opt1",
                        "name": optname,
                        "unit_price": _round(unit * 0.05),
                        "quantity": qty,
                    }
                ]
                req = "option:opt1"
            elif (r < 0.28) if optname else (r < 0.08):  # 「不明」はどの条件でも 8%
                req = "unknown"
            moq = None
            if rng.random() < 0.08:
                moq = _round(qty * rng.choice([1.5, 2, 3]))
            stated = amount
            if rng.random() < 0.03:
                stated = amount - _round(amount * 0.05)  # 小計の誤記（R-B9）
            # 値引きの行は、原本の生成器が表の形で書ける形式（Excel・PDF・スキャン）だけ
            discount = (
                _round(amount * 0.03)
                if rng.random() < 0.08 and fmt in ("xlsx", "pdf", "scan_jpg", "scan_pdf")
                else 0
            )
            doc: dict[str, Any] = {}
            remarks: list[str] = []
            if fmt == "mail_body_en":
                doc["language"] = "en"
            if moq:
                remarks.append(f"Minimum order quantity: {moq}" if fmt == "mail_body_en"
                               else f"最小ロット {moq} {p.unit} からのご注文となります。")  # fmt: skip
            if remarks:
                doc["remarks"] = remarks
            quotes.append(Quote.model_validate({
                "id": f"Q-{case_no[-4:]}-{j:02d}", "supplier": s.code, "format": fmt,
                "channel": "mail" if fmt.startswith("mail") else "upload",
                "quote_no": f"{s.code[-3:]}-{case_no[-4:]}-{j}", "issued_on": issued, "valid_until": valid,
                "lines": [{"description": _describe(p.name, p.name_en, rid, rtext, req, fmt),
                           "unit_price": unit, "quantity": qty, "amount": amount}],
                "stated_subtotal": stated, "min_order_qty": moq, "discount": discount,
                "shipping": shipping, "delivery": delivery, "requirements": {rid: req},
                "options": options, "document": doc or None,
            }))  # fmt: skip
        case = CaseFile.model_validate({
            "case_no": case_no, "title": f"{p.name}（生成）", "department": dept,
            "requester": REQUESTER[dept], "buyer": "kitamura", "created_on": created, "status": "comparing",
            "request": {"product": p.code, "category": p.category, "quantity": qty, "unit": p.unit,
                        "desired_date": desired, "delivery_location": "本社",
                        "budget_account": next(c.budget_account for c in world.catalog.categories if c.code == p.category),
                        "budget_amount": _round(std * qty * rng.uniform(1.05, 1.35)),
                        "estimated_unit_price": std, "requirements": [{"id": rid, "text": rtext}], "priorities": []},
            "quotes": [q.model_dump() for q in quotes],
            "expected": {"judge_date": JUDGE, "quotes": {}, "case_findings": {}, "recommendation": {}, "tier": None},
        })  # fmt: skip
        cases.append(_with_expected(world, case))
    return cases


def _with_expected(world: World, case: CaseFile) -> CaseFile:
    """正解の判定：生成の元データ（正しい値）をそのまま判定エンジンに入れた結果。"""
    ci = replace(case_input(world, case), related_cases=[])
    ev = evaluate(ci, JUDGE)
    r = ev.recommendation
    exp = Expected.model_validate({
        "judge_date": JUDGE,
        "quotes": {qid: {"total": e.total, "total_lower_bound": e.total_lower_bound, "order_quantity": e.order_quantity,
                         "arrival": e.arrival, "missing_fields": e.missing_fields,
                         "findings": {k: f.result for k, f in e.findings.items()}}
                   for qid, e in ev.quotes.items()},
        "case_findings": {k: f.result for k, f in ev.case_findings.items()},
        "recommendation": {"quote": r.quote_id, "total": r.total, "hold": r.hold, "out_of_scope": r.out_of_scope},
        "tier": ev.tier,
    })  # fmt: skip
    return case.model_copy(update={"expected": exp})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--no-escalate", action="store_true")
    ap.add_argument("--mode", default="replay", choices=["live", "auto", "replay"])
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--oracle", action="store_true")
    ap.add_argument("--limit", type=int, default=TOTAL, help="生成する見積の数")
    ap.add_argument("--pause", type=float, default=0.5)
    ap.add_argument("--out")
    ap.add_argument("--only")
    args = ap.parse_args()
    if args.oracle:
        args.mode = "live"
    base = load_world()
    world = replace(base, cases=generate(base, args.limit), fixtures=[], incidents=[])
    result = asyncio.run(extraction.run(args, world=world, kind="generated"))
    out = extraction.RUNS / "generated"
    out.mkdir(parents=True, exist_ok=True)
    name = args.out or ("oracle" if args.oracle else result["label"].replace("+", "_plus_"))
    (out / f"{name}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", "utf-8"
    )
    print(json.dumps(extraction.summarize(result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
