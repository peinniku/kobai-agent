"""申請書エージェント（docs/m4_application.md §3）。

1 回の実行で：事実を集める → 必要な理由を確かめる → 書く（流す）→ 検証 →
通らなければ指摘を渡して 1 回だけ直す。途中の出来事はイベントとして画面へ流す。

    async for event in draft(ctx, instruction=..., llm=..., settings=...):
        ...  # {"type": "step" | "delta" | "check" | "result" | "error", ...}

AI が使えない（キーなし・記録なし・上限）ときは、定型文で下書きする（起草のみ）。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.application.facts import WEEKDAY, FactSheet, short_name
from app.application.template import PLACEHOLDER, template_draft
from app.application.verify import ApplicationBody, CheckResult, check
from app.core.config import Settings
from app.domain.rules import RequiredReason
from app.llm.service import LLMService, Mode
from app.llm.types import LLMError, LLMRequest, LLMResponse, LLMUnavailable, TextPart

PROMPT_VERSION = "6"
TASK_DRAFT = "draft"
TASK_REVISE = "revise"

Event = dict[str, Any]

SYSTEM = """あなたは製造業の購買課で、購買申請書の「理由」の文章を書く担当です。
決裁者が読んで、その発注先でよいかを判断できる文章を書きます。

## 守ること
1. 使ってよいのは【事実】に書かれた内容だけ。金額・日付・日数・率・評価・社名は、事実の文のとおりに書く。
2. 新しい数字を作らない。合計・差額・日数・割合は、事実にあるものだけを使う（自分で計算しない）。
3. 文ごとに、根拠にした事実の番号を文末（句点の前）に [[F3]] の形で付ける。複数なら [[F3]][[F5]]。
4. 【この案件の見積】にない会社の名前を書かない。
5. 既定はだ・である調で、簡潔に書く。1 つの欄は 1〜3 文を目安にする。【担当者の指示】【直す指示】で文体・長さ・順序の指定があれば、既定よりそちらに従う。
6. 見出し・前置き・締めの言葉・「AI として」などの断りは書かない。
7. 人の判断が必要で、事実から理由が分からないときは、推測せず「【理由を書いてください】」と書く。
8. 承認・了承・合意などを、まだ得ていないのに得たように書かない（決裁はこの申請書の後に行う）。

## 各欄に書くこと
- 選定理由：依頼の優先条件（コスト／納期）に照らした主な根拠を、具体的な数字で書く（総調達コスト、着荷と希望納期、評価・納期遵守率、予算内か）。「システムの推薦と同じ」だけを理由にしない。
- 非選定理由：【書く欄】に示した決め手の事実（規程の不適合、選定先より高い・遅い）から 1 つか 2 つを書く。規程の不適合はそれだけで十分な決め手。「システムの推薦と異なる」は理由にならない。決め手がないと示した欄だけ、事実の差を書いて「【理由を書いてください】」を残す。
- 規程が求める理由：その条文が求めることに直接答える。【書く欄】に「事実から書ける」とある理由は事実で書く（第 13 条 3 項なら、最安との差額と、依頼の優先条件から選ぶ理由）。「判断の根拠は事実にない」とある理由は、【担当者の指示】の理由を使うか、事実の部分だけ書いて記入欄を残す。「システムの推薦と同じ」「規程の条件を満たす」「見積が 1 社である」は理由にならない。

## 出力の形（この形だけで出力する）
<<selection_reason>>
選定理由の文章
<<non_selection:見積の番号>>
その見積を選ばなかった理由の文章
<<special:理由のコード>>
規程が求める理由の文章

【書く欄】に挙げた欄をすべて、この順で書く。"""


# ---- 入出力の形 --------------------------------------------------------------------

_MARK = re.compile(r"<<(selection_reason|non_selection:[^>]+|special:[^>]+)>>")


def format_body(body: ApplicationBody) -> str:
    out = [f"<<selection_reason>>\n{body.selection_reason.strip()}"]
    out += [f"<<non_selection:{k}>>\n{v.strip()}" for k, v in body.non_selection.items()]
    out += [f"<<special:{k}>>\n{v.strip()}" for k, v in body.special_reasons.items()]
    return "\n".join(out)


def section_key(marker: str) -> str:
    """出力の印（non_selection:Q-1）→ 本文の欄の名前（non_selection.Q-1）。"""
    if marker == "selection_reason":
        return marker
    kind, _, ident = marker.partition(":")
    return f"{'non_selection' if kind == 'non_selection' else 'special_reasons'}.{ident.strip()}"


def parse_body(text: str, base: ApplicationBody | None = None) -> ApplicationBody:
    """印で区切った文章を欄に分ける。base があれば、出てきた欄だけを置き換える。"""
    body = base.model_copy(deep=True) if base else ApplicationBody()
    parts = _MARK.split(text)
    for i in range(1, len(parts) - 1, 2):
        key, content = section_key(parts[i]), parts[i + 1].strip()
        if key == "selection_reason":
            body.selection_reason = content
        elif key.startswith("non_selection."):
            body.non_selection[key.split(".", 1)[1]] = content
        else:
            body.special_reasons[key.split(".", 1)[1]] = content
    return body


class SectionStream:
    """流れてくる文章を、欄ごとの差分（欄の名前, 文字）に分ける。印の途中で切れても待つ。"""

    def __init__(self) -> None:
        self.buf = ""
        self.section: str | None = None
        self.fresh = False  # 印の直後（先頭の改行を落とす）

    def _emit(self, out: list[tuple[str, str]], text: str) -> None:
        if self.fresh:
            text = text.lstrip("\n")
            if not text:
                return
            self.fresh = False
        if text and self.section:
            out.append((self.section, text))

    def feed(self, chunk: str) -> list[tuple[str, str]]:
        self.buf += chunk
        out: list[tuple[str, str]] = []
        while True:
            m = _MARK.search(self.buf)
            if m is None:
                # 印の書きかけ（「<」「<<non_sel」など）は、次の文字が来るまで出さない
                cut = self.buf.rfind("<<")
                if cut < 0 or ">>" in self.buf[cut:] or len(self.buf) - cut > 64:
                    cut = len(self.buf) - 1 if self.buf.endswith("<") else len(self.buf)
                ready = self.buf[:cut]
                self._emit(out, ready)
                self.buf = self.buf[len(ready) :]
                return out
            self._emit(out, self.buf[: m.start()])
            self.section = section_key(m.group(1))
            self.fresh = True
            self.buf = self.buf[m.end() :]


# ---- 実行の材料 --------------------------------------------------------------------


@dataclass(frozen=True)
class DemoDates:
    """デモの案件の日付の写し方。記録（リプレイ・キャッシュ）はすべて基準日の世界で持つ。"""

    to_demo: Callable[[date], date]
    to_anchor: Callable[[date], date]
    anchor_year: int
    demo_year: int


@dataclass
class DraftContext:
    sheet: FactSheet
    required: list[RequiredReason]
    all_supplier_names: list[str]
    # デモの案件：AI とは基準日の世界の日付で話し、返事をデモの日付へ写す
    demo: DemoDates | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def sections(self) -> list[tuple[str, str]]:
        out = [
            (
                "selection_reason",
                f"選定理由（選定先：{short_name(self.sheet.suppliers[self.sheet.chosen or ''])}）",
            )
        ]
        for qid, name in self.sheet.suppliers.items():
            if qid != self.sheet.chosen:
                basis = self.sheet.basis.get(qid, [])
                note = (
                    f"（決め手の事実：{'・'.join(basis)}）"
                    if basis
                    else "（事実には決め手がない：事実の差を書いて【理由を書いてください】を残す）"
                )
                out.append((f"non_selection:{qid}", f"{short_name(name)}を選ばなかった理由{note}"))
        for r in self.required:
            need = "・".join(
                f.id for key in _REASON_KEYS.get(r.code, ()) if (f := self.sheet.by_key(key))
            )
            cite = f"必ず {need} を引用。" if need else ""
            how = (
                "事実から書ける"
                if r.code in self.sheet.factual_reasons
                else "判断の根拠は事実にない。【担当者の指示】に理由があればそれで書き、"
                "なければ事実の部分だけ書いて【理由を書いてください】を残す"
            )
            out.append((f"special:{r.code}", f"{r.article}：{r.label}（{cite}{how}）"))
        return out

    def needs_judgment(self) -> list[RequiredReason]:
        """担当者の判断が要る理由（事実だけでは「それでもこの発注でよい」と言えないもの）。"""
        return [r for r in self.required if r.code not in self.sheet.factual_reasons]

    def context_text(self) -> str:
        quotes = "\n".join(
            f"- {qid}：{name}（{'選定先' if qid == self.sheet.chosen else '選ばなかった'}）"
            for qid, name in self.sheet.suppliers.items()
        )
        sections = "\n".join(f"- <<{k}>> {label}" for k, label in self.sections())
        return f"【事実】\n{self.sheet.prompt_text()}\n\n【この案件の見積】\n{quotes}\n\n【書く欄】\n{sections}\n"


_REASON_KEYS = {
    "A7-2": ("case.R-A2",),
    "A10": ("chosen.R-B2",),
    "A11": ("chosen.R-B3",),
    "A13-3": ("cheapest", "priority"),
    "A14": ("chosen.R-B4",),
}

# ---- デモの日付 ----------------------------------------------------------------------

_DATE_TOKEN = re.compile(r"(\d{1,2})/(\d{1,2})(?:（[月火水木金土日]）)?|(\d{1,2})月(\d{1,2})日")


def strip_dates(text: str) -> str:
    """記録の鍵に使う：日付を消した文章（デモの日付を写しても同じになる）。"""
    return _DATE_TOKEN.sub("〈日付〉", text)


def shift_dates(text: str, shift: Callable[[date], date], year: int) -> str:
    """記録（基準日の世界）の文章の日付を、デモの日付へ写す。曜日も直す。"""

    def one(m: re.Match[str]) -> str:
        month, day = (
            (int(m.group(1)), int(m.group(2))) if m.group(1) else (int(m.group(3)), int(m.group(4)))
        )
        try:
            d = date(year, month, day)
        except ValueError:
            return m.group(0)
        s = shift(d)
        if m.group(1):
            return (
                f"{s.month}/{s.day}（{WEEKDAY[s.weekday()]}）"
                if "（" in m.group(0)
                else f"{s.month}/{s.day}"
            )
        return f"{s.month}月{s.day}日"

    return _DATE_TOKEN.sub(one, text)


# ---- 実行 -------------------------------------------------------------------------


def _request(ctx: DraftContext, task: str, user_text: str, settings: Settings) -> LLMRequest:
    identity = None
    if ctx.demo is not None:
        # 事実はデモの日付で書かれている。基準日の世界へ戻して渡すと、返事も記録も同じ世界になる
        user_text = shift_dates(user_text, ctx.demo.to_anchor, ctx.demo.demo_year)
        identity = f"{task}:" + hashlib.sha256(strip_dates(user_text).encode()).hexdigest()
    return LLMRequest(
        task=task,
        model=settings.llm_model_draft,
        system=SYSTEM,
        parts=[TextPart(user_text)],
        schema=None,
        prompt_version=PROMPT_VERSION,
        temperature=0.2,
        max_output_tokens=4096,
        identity=identity,
    )


def _translate(ctx: DraftContext, text: str) -> str:
    if ctx.demo is None:
        return text
    return shift_dates(text, ctx.demo.to_demo, ctx.demo.anchor_year)


def _check(ctx: DraftContext, body: ApplicationBody) -> CheckResult:
    return check(body, ctx.sheet, ctx.required, ctx.all_supplier_names)


def _usage(responses: list[LLMResponse]) -> dict[str, Any]:
    return {
        "model": responses[-1].model if responses else None,
        "source": responses[-1].source if responses else None,
        "input_tokens": sum(r.usage.input_tokens for r in responses),
        "output_tokens": sum(r.usage.output_tokens for r in responses),
        "cost_jpy": sum(r.cost_jpy or 0 for r in responses),
        "latency_ms": sum(r.latency_ms for r in responses),
    }


async def _stream_text(
    llm: LLMService, req: LLMRequest, mode: Mode, record: dict[str, Any] | None,
    ctx: DraftContext, *, emit_deltas: bool,
) -> AsyncIterator[Event | LLMResponse]:  # fmt: skip
    parser = SectionStream()
    async for x in llm.stream(req, mode=mode, record=record):
        if isinstance(x, LLMResponse):
            yield x
        elif emit_deltas:
            for section, text in parser.feed(_translate(ctx, x)):
                yield {"type": "delta", "section": section, "text": text}


def _fix_prompt(ctx: DraftContext, body: ApplicationBody, result: CheckResult) -> str:
    issues = "\n".join(
        f"- 欄 {i.section}：{i.message}"
        + (f"（該当：{i.span}）" if i.span else "")
        + (f" 近い事実 → {i.hint}" if i.hint else "")
        for i in result.blocking
        if not (i.kind == "reason" and PLACEHOLDER in (i.span or ""))
    )
    return (
        ctx.context_text()
        + f"\n【いまの申請書】\n{format_body(body)}\n\n【検証の指摘】\n{issues}\n\n"
        "指摘の箇所だけを事実に合わせて直し、ほかの文は変えずに、全体を同じ形で出力してください。"
    )


async def draft(
    ctx: DraftContext, *, instruction: str | None, llm: LLMService, settings: Settings,
    mode: Mode = "auto", record: dict[str, Any] | None = None, autofix: bool = True,
) -> AsyncIterator[Event]:  # fmt: skip
    yield {
        "type": "step",
        "id": "facts",
        "status": "done",
        "label": f"事実を集めました（{len(ctx.sheet.facts)} 件）",
    }
    reasons = "、".join(f"{r.article}（{r.label}）" for r in ctx.required)
    yield {"type": "step", "id": "reasons", "status": "done",
           "label": f"必要な理由：{reasons}" if reasons else "規程が求める特別な理由はありません"}  # fmt: skip
    user = ctx.context_text() + (
        f"\n【担当者の指示】\n{instruction.strip()}\n"
        if instruction and instruction.strip()
        else ""
    )
    responses: list[LLMResponse] = []
    yield {"type": "step", "id": "write", "status": "running", "label": "下書きを書いています"}
    try:
        async for x in _stream_text(
            llm, _request(ctx, TASK_DRAFT, user, settings), mode, record, ctx, emit_deltas=True
        ):
            if isinstance(x, LLMResponse):
                responses.append(x)
            else:
                yield x
    except (LLMUnavailable, LLMError) as e:
        body = template_draft(ctx.sheet, ctx.required)
        yield {
            "type": "step",
            "id": "write",
            "status": "done",
            "label": f"AI が使えないため、定型文で下書きしました（{e}）",
        }
        result = _check(ctx, body)
        yield {"type": "check", "result": result.model_dump()}
        yield {
            "type": "result",
            "body": body.model_dump(),
            "check": result.model_dump(),
            "author": "template",
            "usage": _usage([]),
        }
        return
    body = parse_body(_translate(ctx, str(responses[-1].data.get("text", ""))))
    yield {"type": "step", "id": "write", "status": "done", "label": "下書きを書きました"}
    # 判断の要る理由は、担当者が指示で渡していなければ、AI の文がどうであれ記入欄を残す
    if not (instruction and instruction.strip()):
        added = [r for r in ctx.needs_judgment()
                 if PLACEHOLDER not in body.special_reasons.get(r.code, PLACEHOLDER)]  # fmt: skip
        for r in added:
            body.special_reasons[r.code] = body.special_reasons[r.code].rstrip() + PLACEHOLDER
        if added:
            yield {"type": "step", "id": "judgment", "status": "done",
                   "label": "判断の要る理由（" + "・".join(r.article for r in added) + "）に記入欄を加えました"}  # fmt: skip
    result = _check(ctx, body)
    yield {"type": "check", "result": result.model_dump()}

    # 人の判断が要る理由の記入欄は、AI が直すものではない（担当者が書く）。それ以外の指摘だけ直させる
    waiting = [i for i in result.blocking if i.kind == "reason" and PLACEHOLDER in (i.span or "")]
    if waiting:
        yield {"type": "step", "id": "human", "status": "done",
               "label": f"人の判断が要る理由は、記入欄を残しました（{len(waiting)} か所）"}  # fmt: skip
    if autofix and len(result.blocking) > len(waiting):
        n = len(result.blocking) - len(waiting)
        yield {
            "type": "step",
            "id": "fix",
            "status": "running",
            "label": f"検証の指摘 {n} 件を直しています",
        }
        try:
            fixed: LLMResponse | None = None
            async for x in _stream_text(
                llm,
                _request(ctx, TASK_REVISE, _fix_prompt(ctx, body, result), settings),
                mode,
                record,
                ctx,
                emit_deltas=False,
            ):
                if isinstance(x, LLMResponse):
                    fixed = x
            assert fixed is not None
            responses.append(fixed)
            body2 = parse_body(_translate(ctx, str(fixed.data.get("text", ""))), base=body)
            result2 = _check(ctx, body2)
            if len(result2.blocking) < len(result.blocking):
                body, result = body2, result2
            left = len(result.blocking) - len(waiting)
            yield {"type": "step", "id": "fix", "status": "done",
                   "label": f"{n - left} か所を直しました" + (f"（残り {left} か所は確認してください）" if left else "")}  # fmt: skip
            yield {"type": "check", "result": result.model_dump()}
        except (LLMUnavailable, LLMError):
            yield {
                "type": "step",
                "id": "fix",
                "status": "done",
                "label": "自動では直せませんでした。指摘の箇所を確認してください",
            }
    yield {
        "type": "result",
        "body": body.model_dump(),
        "check": result.model_dump(),
        "author": "ai",
        "usage": _usage(responses),
    }


async def revise(
    ctx: DraftContext, base: ApplicationBody, *, instruction: str, scope: dict[str, str] | None,
    llm: LLMService, settings: Settings, mode: Mode = "auto", record: dict[str, Any] | None = None,
) -> AsyncIterator[Event]:  # fmt: skip
    """指示で直した案（提案）を返す。本文にはまだ入れない（人が採用して版になる）。"""
    if scope and scope.get("section"):
        marker = (
            scope["section"]
            .replace("non_selection.", "non_selection:")
            .replace("special_reasons.", "special:")
        )
        target = (
            f"欄 <<{marker}>> の中の「{scope.get('text', '')}」の部分だけを直し、その欄だけを同じ形で出力してください。"
            if scope.get("text")
            else f"欄 <<{marker}>> だけを直し、その欄だけを同じ形で出力してください。"
        )
    else:
        target = "直すべき箇所だけを直し、全体を同じ形で出力してください。"
    user = (
        ctx.context_text()
        + f"\n【いまの申請書】\n{format_body(base)}\n\n【直す指示】\n{instruction.strip()}\n\n{target}"
    )
    yield {
        "type": "step",
        "id": "revise",
        "status": "running",
        "label": f"「{instruction.strip()[:30]}」で直しています",
    }
    responses: list[LLMResponse] = []
    try:
        async for x in _stream_text(
            llm, _request(ctx, TASK_REVISE, user, settings), mode, record, ctx, emit_deltas=True
        ):
            if isinstance(x, LLMResponse):
                responses.append(x)
            else:
                yield x
    except (LLMUnavailable, LLMError) as e:
        yield {
            "type": "error",
            "message": f"AI が使えないため、指示での修正はできません（{e}）。本文を直接直してください",
        }
        return
    proposal = parse_body(_translate(ctx, str(responses[-1].data.get("text", ""))), base=base)
    result = _check(ctx, proposal)
    yield {"type": "step", "id": "revise", "status": "done", "label": "直した案ができました"}
    yield {"type": "check", "result": result.model_dump()}
    yield {
        "type": "proposal",
        "body": proposal.model_dump(),
        "check": result.model_dump(),
        "usage": _usage(responses),
    }


def demo_dates_of(anchor: date, shift_days: int) -> DemoDates:
    """AppMeta の基準日と移動量から、日付の写し方を作る（シードと同じ写し方）。"""
    from app.seed.dates import DateMapper

    m = DateMapper(anchor, anchor + timedelta(days=shift_days))
    return DemoDates(m, m.back, anchor.year, m(anchor).year)
