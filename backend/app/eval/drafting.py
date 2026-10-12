"""申請書エージェントの評価（docs/m4_application.md §10）。

基準案件ごとに、推薦どおり・推薦以外を選んだ下書きと、画面の指示（4 種）・差し戻しコメントでの修正を
実際のモデルで流し、コードの検証（R-D1）と指示に従ったかを機械で見る。

    uv run python -m app.eval.drafting                 # 実際のモデルで（キーが必要）
    uv run python -m app.eval.drafting --record        # 結果を domain/replays/ に記録（デモ・CI 用）
    uv run python -m app.eval.drafting --mode replay   # 記録だけで（キー不要）

案件の文脈はアプリと同じ道（データベースの案件 → 事実の一覧）で作る。記録の鍵がアプリと一致するので、
デモの案件は記録から流れる。選択を変えた場面はトランザクションの中だけで変え、最後に戻す。
データベースはシード済みであること。
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.application import agent, service
from app.application.agent import PROMPT_VERSION, DraftContext
from app.application.verify import ApplicationBody, foreign_spans
from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.ingest.service import load_case
from app.llm.service import LLMService, MemoryCallStore
from app.models import Case

print = functools.partial(print, flush=True)

RUNS = Path(__file__).resolve().parents[3] / "docs" / "eval" / "runs" / "drafting"

# 画面の指示の候補（frontend の DEFAULT_CHIPS と同じ文字列。デモで押すと記録から流れる）
CHIPS = ["簡潔に", "納期の根拠を先に", "です・ます調で", "非選定理由は 1 文で"]
RETURN_PREFIX = (
    "決裁者の差し戻しコメントを反映して直す："  # ApplicationPage の RETURN_PREFIX と同じ
)
RETURN_COMMENT = "非選定理由に、各社の納期も書き添えてください"
RETURN_COMMENT_SINGLE = (
    "選定理由に、必須条件を満たしていることも書き添えてください"  # 非選定理由がない案件
)
# 人の判断が要る理由（第 7 条 2 項・第 10 条・第 11 条・第 14 条）を、担当者が起草の前に補足で渡す場面。
# 0521 は受け入れで実際に書かれた中国語の補足そのもの（日本語の文に直して組み込めるか）
HINTS = {
    "REQ-2026-0521": ("A14", "我们之前在这家公司多次采购", ("取引", "実績", "発注")),
    "REQ-2026-0533": (
        "A7-2",
        "第7条2項の理由：既設の同型モニターと機種をそろえる必要があり、この機種を扱う取引先がほかにないため",
        ("機種",),
    ),
}
# 下書きの後に、記入欄を指示で埋める場面（受け入れで失敗した操作そのもの）
FILL = {"REQ-2026-0521": ("A14", "理由：我们之前在这家公司多次采购", ("取引", "実績", "発注"))}
PLACEHOLDER = "【理由を書いてください】"
BLOCKING_FACT_KINDS = {"number", "date", "name", "claim"}


@dataclass
class Run:
    case: str
    scenario: str  # draft / draft-alt / revise
    quote: str
    instruction: str | None = None
    required: list[str] = field(default_factory=list)
    first_ok: bool | None = None  # 最初の下書きが検証を通ったか（自動の直しの前）
    final_ok: bool = False
    fixed: bool = False  # 自動の直しが走ったか
    first_blocks: list[str] = field(default_factory=list)
    final_blocks: list[str] = field(default_factory=list)
    reasons_covered: bool = True
    needs_human: bool = False  # 止まったのは、人の判断が要る理由の記入欄だけ
    changed: list[str] = field(default_factory=list)  # 修正で変わった欄
    followed: bool | None = None  # 指示に従ったか（機械で見る）
    out_of_scope: list[str] = field(default_factory=list)  # 変わるべきでないのに変わった欄
    note: str = ""
    author: str | None = None
    calls: int = 0
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    cost_jpy: float = 0.0
    error: str | None = None
    body: dict[str, Any] = field(default_factory=dict)


def _blocks(check: dict[str, Any]) -> list[str]:
    return [
        f"{i['section']}:{i['kind']}:{i.get('span') or i['message']}"
        for i in check["issues"]
        if i["severity"] == "block"
    ]


def _covered(check: dict[str, Any], ctx: DraftContext) -> bool:
    need = {f"special_reasons.{r.code}" for r in ctx.required}
    return not any(
        i["severity"] == "block" and i["kind"] in ("reason", "section") and i["section"] in need
        for i in check["issues"]
    )


def _needs_human(check: dict[str, Any]) -> bool:
    blocks = [i for i in check["issues"] if i["severity"] == "block"]
    return bool(blocks) and all(
        i["kind"] == "reason" and PLACEHOLDER in (i.get("span") or "")
        for i in blocks
    )  # fmt: skip


def _sections(body: ApplicationBody) -> dict[str, str]:
    out = {"selection_reason": body.selection_reason}
    out |= {f"non_selection.{k}": v for k, v in body.non_selection.items()}
    out |= {f"special_reasons.{k}": v for k, v in body.special_reasons.items()}
    return out


_CITE = re.compile(r"\[\[F\d+\]\]")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _CITE.sub("", text).split("。") if s.strip()]


def _judge(
    instruction: str, before: dict[str, str], after: dict[str, str], changed: list[str]
) -> tuple[bool, list[str], str]:
    """指示に従ったか・範囲の外が変わっていないかを、機械で見られる範囲で見る。"""
    non = [k for k in after if k.startswith("non_selection.")]
    if instruction == "簡潔に":
        a, b = sum(map(len, before.values())), sum(map(len, after.values()))
        return a > b, [], f"{a} → {b} 文字"
    if instruction == "納期の根拠を先に":
        # 「〇〇に発注する。」だけの結論の文は飛ばし、根拠の最初の文を見る
        sents = _sentences(after["selection_reason"])
        first = [x for x in sents if not re.fullmatch(r".{1,30}に発注する", x)][:1]
        ok = bool(first) and any(w in first[0] for w in ("着荷", "納期", "納品"))
        return (
            ok,
            # 規程が求める理由（第 13 条 3 項など）の納期の根拠を前に出すのも指示の範囲
            [
                k
                for k in changed
                if k != "selection_reason" and not k.startswith("special_reasons.")
            ],
            f"最初の文：{first[0][:40] if first else ''}",
        )
    if instruction == "です・ます調で":
        sents = [s for t in after.values() for s in _sentences(t) if "【" not in s]
        polite = [s for s in sents if re.search(r"(です|ます|ました|でした|ません)$", s)]
        return len(polite) == len(sents), [], f"丁寧体 {len(polite)}/{len(sents)} 文"
    if instruction == "非選定理由は 1 文で":
        counts = [len(_sentences(after[k])) for k in non]
        return all(c == 1 for c in counts), [k for k in changed if k not in non], f"文の数 {counts}"
    if instruction == RETURN_PREFIX + RETURN_COMMENT_SINGLE:
        ok = "selection_reason" in changed and "必須" in after["selection_reason"]
        return ok, [k for k in changed if k != "selection_reason"], "選定理由に必須条件"
    if instruction.startswith(RETURN_PREFIX):
        ok = all(any(w in after[k] for w in ("着荷", "納期", "納品", "営業日")) for k in non)
        return ok, [k for k in changed if k not in non], "非選定理由すべてに納期"
    return True, [], ""


def _usage(r: Run, usage: dict[str, Any], calls: int) -> None:
    r.calls += calls
    r.model = usage.get("model") or r.model
    r.input_tokens += usage.get("input_tokens", 0)
    r.output_tokens += usage.get("output_tokens", 0)
    r.cost_jpy += usage.get("cost_jpy", 0) or 0
    r.latency_ms += usage.get("latency_ms", 0)


async def _context(case_no: str, quote: str | None) -> tuple[DraftContext, str]:
    async with get_sessionmaker()() as s:
        case = await load_case(s, case_no)
        assert case is not None
        # 画面で選択を変えていても、評価は場面どおり（None＝推薦）で行う
        case.selected_quote_key = quote
        ctx, ev = await service.context_for(s, case)
        await s.rollback()
        assert ev.chosen is not None
        return ctx, ev.chosen


async def _draft(llm: LLMService, s: Settings, args: argparse.Namespace, no: str, quote: str | None,
                 scenario: str, instruction: str | None = None,
                 ) -> tuple[Run, ApplicationBody | None, DraftContext]:  # fmt: skip
    ctx, chosen = await _context(no, quote)
    r = Run(no, scenario, chosen, instruction=instruction, required=[x.code for x in ctx.required])
    rec = {"case": no, "scenario": scenario, "quote": chosen} if args.record else None
    t0 = time.perf_counter()
    try:
        events = [e async for e in agent.draft(ctx, instruction=instruction, llm=llm, settings=s,
                                               mode=args.mode, record=rec)]  # fmt: skip
    except Exception as e:
        r.error = repr(e)
        return r, None, ctx
    checks = [e["result"] for e in events if e["type"] == "check"]
    result = events[-1]
    r.first_ok, r.first_blocks = checks[0]["ok"], _blocks(checks[0])
    r.final_ok, r.final_blocks = result["check"]["ok"], _blocks(result["check"])
    r.fixed = any(e["type"] == "step" and e.get("id") == "fix" for e in events)
    r.reasons_covered = _covered(result["check"], ctx)
    r.needs_human = _needs_human(result["check"])
    r.author = result["author"]
    if r.author == "template" and args.mode == "live":
        r.error = "AI が使えず定型文になった（上限・障害）"
    r.body = result["body"]
    _usage(r, result["usage"], (1 + int(r.fixed)) if r.author == "ai" else 0)
    r.latency_ms = r.latency_ms or int((time.perf_counter() - t0) * 1000)
    return r, ApplicationBody.model_validate(result["body"]), ctx


async def _revise(llm: LLMService, s: Settings, args: argparse.Namespace, ctx: DraftContext,
                  no: str, base: ApplicationBody, instruction: str) -> Run:  # fmt: skip
    r = Run(no, "revise", ctx.sheet.chosen or "", instruction=instruction,
            required=[x.code for x in ctx.required])  # fmt: skip
    rec = {"case": no, "scenario": "revise", "instruction": instruction} if args.record else None
    try:
        events = [e async for e in agent.revise(ctx, base, instruction=instruction, scope=None,
                                                llm=llm, settings=s, mode=args.mode, record=rec)]  # fmt: skip
    except Exception as e:
        r.error = repr(e)
        return r
    last = events[-1]
    if last["type"] != "proposal":
        r.error = last.get("message", "提案が返らなかった")
        return r
    proposal = ApplicationBody.model_validate(last["body"])
    before, after = _sections(base), _sections(proposal)
    # 数字の前後の空白だけの違いは「変わった」に数えない
    squash = lambda t: re.sub(r"\s+", "", t or "")  # noqa: E731
    r.changed = [k for k in after if squash(after[k]) != squash(before.get(k))]
    r.followed, r.out_of_scope, r.note = _judge(instruction, before, after, r.changed)
    r.final_ok, r.final_blocks = last["check"]["ok"], _blocks(last["check"])
    r.reasons_covered = _covered(last["check"], ctx)
    r.needs_human = _needs_human(last["check"])
    r.body = last["body"]
    _usage(r, last["usage"], 1)
    return r


def _alternatives(chosen: str, selectable: list[str]) -> list[str]:
    return [q for q in selectable if q != chosen]


async def _selectable(case_no: str) -> tuple[str | None, list[str]]:
    async with get_sessionmaker()() as s:
        case = await load_case(s, case_no)
        assert case is not None
        case.selected_quote_key = None  # 推薦を基準にする（画面の選択に左右されない）
        _, ev = await service.evaluation_for(s, case)
        out = ev.chosen, [k for k, q in ev.quotes.items() if q.selectable]
        await s.rollback()
        return out


async def run(args: argparse.Namespace) -> dict[str, Any]:
    base = get_settings()
    # 評価では記録の文章を待たずに流す（デモの見え方の速さは要らない）
    s = Settings(
        **{
            **base.model_dump(),
            "llm_model_draft": args.model or base.llm_model_draft,
            "replay_stream_cps": 0,
        }
    )
    llm = LLMService(s, MemoryCallStore())
    async with get_sessionmaker()() as db:
        nos = (await db.scalars(select(Case.case_no).where(Case.is_demo_fixture)
                                .order_by(Case.case_no))).all()  # fmt: skip
    if args.only:
        nos = [n for n in nos if n in args.only.split(",")]
    runs: list[Run] = []
    skipped: list[str] = []
    for no in nos:
        chosen, selectable = await _selectable(no)
        if chosen is None:
            skipped.append(no)
            print(f"{no}: 選べる見積がないので申請書を作らない")
            continue
        r, body, ctx = await _draft(llm, s, args, no, None, "draft")
        runs.append(r)
        print(f"{no} draft {r.quote}: first={r.first_ok} final={r.final_ok} {r.error or ''}")
        await asyncio.sleep(args.pause)
        for alt in _alternatives(chosen, selectable):
            ra, _, _ = await _draft(llm, s, args, no, alt, "draft-alt")
            runs.append(ra)
            print(f"{no} draft-alt {alt}: first={ra.first_ok} final={ra.final_ok} {ra.error or ''}")
            await asyncio.sleep(args.pause)
        if no in HINTS:
            code, hint, words = HINTS[no]
            rh, _, _ = await _draft(llm, s, args, no, None, "draft-hint", hint)
            text = rh.body.get("special_reasons", {}).get(code, "")
            rh.followed = (
                PLACEHOLDER not in text
                and any(w in text for w in words)
                and not foreign_spans(text)
            )
            rh.note = f"{code}：{text[:60]}"
            runs.append(rh)
            print(f"{no} draft-hint: followed={rh.followed} final={rh.final_ok} {rh.error or ''}")
            await asyncio.sleep(args.pause)
        if body is None or args.drafts_only:
            continue
        if no in FILL:
            code, fill, words = FILL[no]
            rf = await _revise(llm, s, args, ctx, no, body, fill)
            text = rf.body.get("special_reasons", {}).get(code, "")
            rf.followed = (
                PLACEHOLDER not in text
                and any(w in text for w in words)
                and not foreign_spans(text)
            )
            rf.note = f"{code}：{text[:60]}"
            runs.append(rf)
            print(f"{no} revise-fill: followed={rf.followed} ok={rf.final_ok} {rf.error or ''}")
            await asyncio.sleep(args.pause)
        comment = RETURN_COMMENT if body.non_selection else RETURN_COMMENT_SINGLE
        for instruction in [*CHIPS, RETURN_PREFIX + comment]:
            rr = await _revise(llm, s, args, ctx, no, body, instruction)
            runs.append(rr)
            print(f"{no} revise「{instruction[:16]}」: followed={rr.followed} ok={rr.final_ok} "
                  f"changed={len(rr.changed)} out={rr.out_of_scope} {rr.error or ''}")  # fmt: skip
            await asyncio.sleep(args.pause)
    return {
        "label": s.llm_model_draft,
        "mode": args.mode,
        "prompt_version": PROMPT_VERSION,
        "ran_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "skipped": skipped,
        "runs": [asdict(r) for r in runs],
    }


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    runs = result["runs"]
    drafts = [r for r in runs if r["scenario"] in ("draft", "draft-alt")]
    hints = [r for r in runs if r["scenario"] == "draft-hint"]
    revs = [r for r in runs if r["scenario"] == "revise"]
    fact_blocks = [
        b for r in runs for b in r["final_blocks"] if b.split(":")[1] in BLOCKING_FACT_KINDS
    ]
    return {
        "label": result["label"],
        "drafts": len(drafts),
        "draft_errors": sum(1 for r in drafts if r["error"]),
        "first_ok": sum(1 for r in drafts if r["first_ok"]),
        "final_ok": sum(1 for r in drafts if r["final_ok"]),
        "stopped_for_human_reason": sum(1 for r in drafts if r["needs_human"]),
        "other_failures": sum(1 for r in drafts if not r["final_ok"] and not r["needs_human"]),
        "hints": len(hints),
        "hints_used": sum(1 for r in hints if r["followed"] and r["final_ok"]),
        "autofixed": sum(1 for r in drafts if r["fixed"]),
        "with_required": sum(1 for r in drafts if r["required"]),
        "reasons_covered": sum(1 for r in drafts if r["required"] and r["reasons_covered"]),
        "revisions": len(revs),
        "revise_errors": sum(1 for r in revs if r["error"]),
        "followed": sum(1 for r in revs if r["followed"]),
        "in_scope": sum(1 for r in revs if not r["error"] and not r["out_of_scope"]),
        "revise_ok": sum(1 for r in revs if r["final_ok"]),
        "revise_stopped_for_human_reason": sum(1 for r in revs if r["needs_human"]),
        "stopped_fact_issues": len(fact_blocks),
        "calls": sum(r["calls"] for r in runs),
        "latency_avg_s": sum(r["latency_ms"] for r in runs) / max(1, len(runs)) / 1000,
        "cost_total_jpy": sum(r["cost_jpy"] for r in runs),
        "tokens_in": sum(r["input_tokens"] for r in runs),
        "tokens_out": sum(r["output_tokens"] for r in runs),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="live", choices=["live", "auto", "replay"])
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--only", help="案件番号をカンマ区切りで")
    ap.add_argument("--pause", type=float, default=2.0, help="呼び出しの間隔（秒）")
    ap.add_argument("--out", help="結果の JSON の名前")
    ap.add_argument("--model", help="起草のモデル（既定は設定の llm_model_draft）")
    ap.add_argument("--drafts-only", action="store_true", help="下書きだけ（修正の場面を除く）")
    args = ap.parse_args()
    result = asyncio.run(run(args))
    RUNS.mkdir(parents=True, exist_ok=True)
    name = args.out or result["label"]
    (RUNS / f"{name}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    print(json.dumps(summarize(result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
