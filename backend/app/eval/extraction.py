"""抽出の評価（docs/m3_ingest.md §10）。生成した原本すべてを読み、正解と照らし合わせる。

    uv run python -m app.eval.extraction                       # 既定の流れ（安いモデル＋引き上げ）
    uv run python -m app.eval.extraction --model gemini-3.8-flash --no-escalate
    uv run python -m app.eval.extraction --record              # 結果を domain/replays/ に記録
    uv run python -m app.eval.extraction --mode replay         # 記録だけで（キー不要）
    uv run python -m app.eval.extraction --oracle              # 理想の読み取り手（基準線）

結果は JSON（docs/eval/runs/）に残し、--report で Markdown の表にする。
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.docgen import render
from app.domain.loader import World, load_world
from app.domain.rules import evaluate
from app.domain.schema import CaseFile, Quote
from app.domain.world_input import case_input
from app.eval.oracle import oracle_answer
from app.ingest.extract import Extraction, extract_quote, prompt_version
from app.ingest.normalize import QuoteDraft, SupplierRef, build_draft
from app.ingest.preprocess import preprocess
from app.llm.pricing import estimate_jpy
from app.llm.providers.fake import FakeProvider
from app.llm.service import LLMService, MemoryCallStore
from app.llm.types import LLMError

print = functools.partial(print, flush=True)

RUNS = Path(__file__).resolve().parents[3] / "docs" / "eval" / "runs"


@dataclass
class DocResult:
    quote: str
    kind: str  # case / anomaly
    format: str
    fields: int = 0
    correct: int = 0
    wrong: list[str] = field(default_factory=list)
    key_all_correct: bool = False  # 総調達コストと判定に効く項目がすべて正しい
    expected_review: list[str] = field(default_factory=list)
    flagged: list[str] = field(default_factory=list)  # 「要確認」になった項目
    review_ok: bool = True  # 期待した「要確認」がすべて出た
    wrong_but_flagged: bool = False  # 誤りがあったが「要確認」で止まった
    sources: int = 0
    sources_verified: int = 0
    escalated: bool = False
    model: str | None = None
    model_version: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    cost_jpy: float = 0.0
    error: str | None = None
    tax_basis: str | None = None
    issues: list[str] = field(default_factory=list)
    draft: dict[str, Any] = field(default_factory=dict)  # 間違えた項目の読み取り値


def _expected(world: World, case: CaseFile, q: Quote) -> dict[str, Any]:
    """比べる項目と正解。オプションは名前で、必須条件はオプション名に直して比べる。"""
    names = {o.id: o.name for o in q.options}
    return {
        "supplier": q.supplier,
        "quote_no": q.quote_no,
        "issued_on": q.issued_on,
        "valid_until": q.valid_until,
        **{
            f"lines[{i}].{f}": getattr(li, f)
            for i, li in enumerate(q.lines)
            for f in ("quantity", "unit_price", "amount")
        },
        "line_count": len(q.lines),
        "stated_subtotal": q.stated_subtotal,
        "discount": q.discount,
        "shipping": q.shipping.model_dump(),
        "delivery": q.delivery.model_dump(exclude={"text"}),
        "min_order_qty": q.min_order_qty,
        "options": sorted((o.name, o.unit_price, o.quantity) for o in q.options),
        **{
            f"requirements.{k}": (names.get(v[7:], v) if v.startswith("option:") else v)
            for k, v in q.requirements.items()
        },
    }


def _got(d: QuoteDraft) -> dict[str, Any]:
    names = {o.id: o.name for o in d.options}
    lines_sum = sum(li.amount or 0 for li in d.lines)
    return {
        "supplier": d.supplier_code,
        "quote_no": d.quote_no,
        "issued_on": d.issued_on,
        "valid_until": d.valid_until,
        **{
            f"lines[{i}].{f}": getattr(li, f)
            for i, li in enumerate(d.lines)
            for f in ("quantity", "unit_price", "amount")
        },
        "line_count": len(d.lines),
        # 小計の欄がない原本（メールなど）では、判定と同じく明細の合計を小計とみなす
        "stated_subtotal": d.stated_subtotal if d.stated_subtotal is not None else lines_sum,
        "discount": d.discount,
        "shipping": d.shipping.model_dump(),
        "delivery": d.delivery.model_dump(exclude={"text"}),
        "min_order_qty": d.min_order_qty,
        "options": sorted((o.name, o.unit_price, o.quantity) for o in d.options),
        **{
            f"requirements.{k}": (names.get(v[7:], v) if v.startswith("option:") else v)
            for k, v in d.requirements.items()
        },
    }


# 総調達コスト・判定に効く項目（品名や見積番号の表記ゆれは含めない）
KEY_FIELDS = ("supplier", "valid_until", "lines[", "line_count", "stated_subtotal", "discount",
              "shipping", "delivery", "min_order_qty", "requirements.")  # fmt: skip


def _names_match(a: list[tuple[str, int, int]], b: list[tuple[str, int, int]]) -> bool:
    """オプションは価格がそろい、名前が近ければ同じとみなす（括弧や空白の違いを許す）。"""
    if len(a) != len(b):
        return False
    from app.ingest.preprocess import normalize_for_match as n

    return all(
        pa == pb and qa == qb and (n(na) in n(nb) or n(nb) in n(na))
        for (na, pa, qa), (nb, pb, qb) in zip(a, b, strict=True)
    )


def score(world: World, case: CaseFile, q: Quote, d: QuoteDraft, res: DocResult) -> None:
    exp, got = _expected(world, case, q), _got(d)
    for k, v in exp.items():
        res.fields += 1
        g = got.get(k)
        ok = _names_match(v, g or []) if k == "options" else g == v
        if k.startswith("requirements.") and not ok and isinstance(v, str) and isinstance(g, str):
            from app.ingest.preprocess import normalize_for_match as n

            ok = n(v) in n(g) or n(g) in n(v)
        if ok:
            res.correct += 1
        else:
            res.wrong.append(k)
    res.key_all_correct = not any(w.startswith(KEY_FIELDS) for w in res.wrong)
    res.flagged = sorted({i.field for i in d.issues})
    res.tax_basis = d.tax_basis
    res.issues = [f"{i.field}: {i.message}" for i in d.issues]
    res.draft = {k: str(got.get(k)) for k in res.wrong}
    fx = next((f for f in world.fixtures if f.quote.id == q.id), None)
    res.expected_review = list(fx.expect.review) if fx else []
    leaf = {f.split(".")[-1].split("[")[0] for f in res.flagged}
    res.review_ok = all(r in leaf for r in res.expected_review)
    res.wrong_but_flagged = bool(res.wrong) and bool(d.key_issues)
    res.sources = len(d.sources)
    res.sources_verified = sum(1 for s in d.sources.values() if s.verified)


async def run(
    args: argparse.Namespace, world: World | None = None, kind: str = "case"
) -> dict[str, Any]:
    """world を渡すと、その案件の見積だけを読む（生成した評価データなど。異常系の原本は含めない）。"""
    own = world is not None
    world = world or load_world()
    base = get_settings()
    settings = Settings(
        **{**base.model_dump(), "llm_model_extract": args.model or base.llm_model_extract}
    )
    sup = [SupplierRef(s.code, s.name, s.name_en) for s in world.suppliers]
    jobs = [(c, q, kind) for c in world.cases for q in c.quotes]
    if not own:
        jobs += [(world.case(f.case), f.quote, "anomaly") for f in world.fixtures]
    if args.only:
        jobs = [j for j in jobs if j[1].id in args.only.split(",")]
    results: list[DocResult] = []
    drafts: dict[str, QuoteDraft] = {}
    for case, q, kind in jobs:
        r = render(world, case, q)
        res = DocResult(quote=q.id, kind=kind, format=q.format)
        t0 = time.perf_counter()
        try:
            if args.oracle:
                view = preprocess(r.filename, r.content)
                answer = oracle_answer(world, case, q, view)
                fake = FakeProvider(lambda _r, a=answer: a)
                llm = LLMService(settings, MemoryCallStore(), live=lambda _m, f=fake: f)
            else:
                llm = LLMService(settings, MemoryCallStore())
            out: Extraction = await extract_quote(
                filename=r.filename, data=r.content, request=case.request, suppliers=sup, llm=llm,
                settings=settings, mode=args.mode, identity=f"doc:{r.sha256}", escalate=not args.no_escalate,
                record={"file": r.filename, "quote": q.id, "kind": kind} if args.record else None,
            )  # fmt: skip
            d = out.draft
            a = out.chosen
            res.escalated, res.model, res.model_version = (
                out.escalated,
                a.model,
                a.response.model_version,
            )
            res.input_tokens = sum(x.response.usage.input_tokens for x in out.attempts)
            res.output_tokens = sum(x.response.usage.output_tokens for x in out.attempts)
            res.latency_ms = sum(x.response.latency_ms for x in out.attempts)
            res.cost_jpy = 0.0 if args.oracle else round(out.cost_jpy, 4)
            if args.mode == "replay":
                # 記録を読むだけなら費用はかからないが、報告には記録したときの費用（推定）を載せる
                res.cost_jpy = round(
                    sum(
                        estimate_jpy(x.response.model, x.response.usage, settings.usd_jpy) or 0
                        for x in out.attempts
                    ),
                    4,
                )
            if args.oracle:
                res.input_tokens = res.output_tokens = 0
        except LLMError as e:
            res.error = str(e)
            d = QuoteDraft()
            view = preprocess(r.filename, r.content)
            d = build_draft(
                {},
                document_text=None,
                request_unit=case.request.unit,
                requirement_ids=[],
                suppliers=sup,
            )
        if not res.latency_ms:
            res.latency_ms = int((time.perf_counter() - t0) * 1000)
        score(world, case, q, d, res)
        drafts[q.id] = d
        results.append(res)
        mark = "✓" if res.key_all_correct else ("△" if res.wrong_but_flagged else "×")
        print(f"{mark} {q.id:10} {q.format:13} {res.correct}/{res.fields}  {res.latency_ms / 1000:5.1f}s  "
              f"¥{res.cost_jpy:.3f}{'  ↑' if res.escalated else ''}  {', '.join(res.wrong)}{'  ERR ' + res.error if res.error else ''}")  # fmt: skip
        if args.mode != "replay" and not args.oracle and not res.error:
            await asyncio.sleep(args.pause)

    # 抽出 → 判定まで通したときの、基準案件の判定・推薦
    cases = []
    for c in world.cases:
        if not c.quotes or any(q.id not in drafts for q in c.quotes):
            continue
        quotes = [
            drafts[q.id].to_quote(
                quote_id=q.id, fmt=q.format, channel=q.channel, fallback_issued=q.issued_on
            )
            for q in c.quotes
        ]
        if any(x is None for x in quotes):
            cases.append({"case": c.case_no, "ok": False, "reason": "判定に渡せない見積がある"})
            continue
        ev = evaluate(
            case_input(world, c, [x for x in quotes if x]), judge_date=c.expected.judge_date
        )
        wrong = []
        for qid, e in c.expected.quotes.items():
            if ev.quotes[qid].total != e.total:
                wrong.append(f"{qid} 総調達コスト {ev.quotes[qid].total} ≠ {e.total}")
            got = {r: f.result for r, f in ev.quotes[qid].findings.items()}
            if got != e.findings:
                wrong.append(f"{qid} 判定 {sorted(k for k in got if got[k] != e.findings.get(k))}")
        want = c.expected.recommendation.quote if c.expected.recommendation else None
        if ev.recommendation.quote_id != want:
            wrong.append(f"推薦 {ev.recommendation.quote_id} ≠ {want}")
        cases.append({"case": c.case_no, "ok": not wrong, "wrong": wrong})
        print(f"{'✓' if not wrong else '×'} {c.case_no}  {'; '.join(wrong)}")

    label = (
        "oracle"
        if args.oracle
        else (
            settings.llm_model_extract
            + ("" if args.no_escalate else f"+{settings.llm_model_extract_escalate}")
        )
    )
    return {
        "label": label,
        "mode": args.mode,
        "prompt_version": prompt_version(),
        "ran_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "documents": [asdict(r) for r in results],
        "cases": cases,
    }


def summarize(run: dict[str, Any]) -> dict[str, Any]:
    docs = run["documents"]
    n = len(docs)
    wrong = [d for d in docs if not d["key_all_correct"]]
    return {
        "label": run["label"],
        "documents": n,
        "field_accuracy": sum(d["correct"] for d in docs) / max(1, sum(d["fields"] for d in docs)),
        "key_all_correct": sum(d["key_all_correct"] for d in docs),
        "wrong_but_flagged": sum(d["wrong_but_flagged"] for d in wrong),
        "silent_errors": sum(1 for d in wrong if not d["wrong_but_flagged"]),
        "review_ok": sum(d["review_ok"] for d in docs if d["expected_review"]),
        "review_expected": sum(1 for d in docs if d["expected_review"]),
        "cases_ok": sum(c["ok"] for c in run["cases"]),
        "cases": len(run["cases"]),
        "escalated": sum(d["escalated"] for d in docs),
        "verified": sum(d["sources_verified"] for d in docs)
        / max(1, sum(d["sources"] for d in docs if d["format"] not in ("scan_jpg", "scan_pdf"))),
        "latency_avg_s": sum(d["latency_ms"] for d in docs) / max(1, n) / 1000,
        "cost_total_jpy": sum(d["cost_jpy"] for d in docs),
        "tokens_in": sum(d["input_tokens"] for d in docs),
        "tokens_out": sum(d["output_tokens"] for d in docs),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--no-escalate", action="store_true")
    ap.add_argument("--mode", default="live", choices=["live", "auto", "replay"])
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--oracle", action="store_true")
    ap.add_argument("--only", help="見積 id をカンマ区切りで")
    ap.add_argument(
        "--pause", type=float, default=2.0, help="呼び出しの間隔（秒）。無料枠の回数制限を避ける"
    )
    ap.add_argument("--out", help="結果の JSON の名前")
    args = ap.parse_args()
    if args.oracle:
        args.mode = "live"
    result = asyncio.run(run(args))
    RUNS.mkdir(parents=True, exist_ok=True)
    name = args.out or result["label"].replace("+", "_plus_")
    (RUNS / f"{name}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    s = summarize(result)
    print(json.dumps(s, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
