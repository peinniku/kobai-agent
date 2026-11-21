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

PROMPT_VERSION = "12"
TASK_DRAFT = "draft"
TASK_REVISE = "revise"

Event = dict[str, Any]

SYSTEM = """あなたは製造業の購買課のベテラン購買担当です。購買申請書の「理由」の欄を書きます。
読むのは決裁者（課長・部長）です。「なぜこの会社なのか、ほかではなぜいけないのか、何を諦めたのか」が 1 回読んで分かり、担当者がほとんど直さずに提出できる文章にします。

## 守ること（検証で止まる）
1. 金額・日付・日数・率・評価・社名は【事実】の文のとおりに書く。自分で計算しない（差額・率も事実にあるものだけ）。
2. 数字・日付を書いた文には、文末（句点の前）に根拠の番号を [[F3]] の形で付ける。数字のない文には付けなくてよい。
3. 【この案件の見積】にない会社の名前を書かない。
4. 承認・了承・合意などを、まだ得ていないのに得たように書かない（決裁はこの申請書の後に行う）。
5. 日本語で書く。【担当者の補足・指示】が中国語・英語などでも、内容を日本語の申請書の文に直して組み込む。補足の文をそのまま写さない。補足にない事情や評価を足さない（弱い理由を強く言い換えない）。
   補足が事実を述べるだけなら、その事実だけを書く。品質・信頼性などの評価や「多数」「常に」などの誇張を自分で加えない。
   補足がないときは、取引の実績・過去の使用・社内の事情など、事実の一覧にない事柄を一切書かない。
6. 事実にも担当者の補足にもない判断は書かず、「【理由を書いてください】」と書く。
7. 【担当者の補足・指示】は、判断の要る理由の材料として必ず使う。どの条文の理由かが書かれていなくても、内容が当てはまる欄（「判断の根拠は事実にない」と示した欄）に、事実と組み合わせて書く。

## 書き方
- だ・である調。前置き・見出し・締めの挨拶・「AI として」の断りは書かない。
- 【論点メモ】の筋道に沿って書く。メモは材料の並びで、そのまま箇条にしない。
- 選定理由：3〜5 文。最初の文で結論と主な決め手を言う。次に比較（最安や見かけの価格との違い、差額と率）、依頼の事情（優先条件と、依頼の補足にある背景）に照らした判断、決裁者が知っておくべき注意点の順。数字は決め手になるものだけを使い、事実を 1 つずつ並べない。
- 非選定理由：1〜2 文。【書く欄】に示した決め手の事実を使い、「それが依頼に対して何を意味するか」まで書く（例：予算を超えるため選べない、納期優先の依頼に対して余裕が小さい）。「システムの推薦と異なる」は理由にならない。決め手がないと示した欄は、事実の差を書いて「【理由を書いてください】」を残す。
- 規程が求める理由：その条文が求めることに直接答える。【書く欄】に「事実から書ける」とあれば事実で論じる。「判断の根拠は事実にない」とあれば、担当者の補足・指示の理由を日本語の文にして書き、なければ事実の部分だけ書いて記入欄を残す。「推薦と同じ」「規程の条件を満たす」「見積が 1 社である」は理由にならない。
- 「システムの推薦と同じ」は書かない（決裁者は申請書の要約で分かる）。推薦と異なる選択のときは、最初の文を「システムの推薦とは異なるが、〇〇に発注する。」とする。
- 決め手は 1〜2 つに絞る。予算内・納期に間に合うは、ほかの見積も満たしているなら決め手として並べず、条件を満たすことを短く添える。見積が 1 社だけなら「最も安い」「最も早い」とは書かない。
- 非選定理由は必ず結論まで書く（「〜ため選定しなかった」または【書く欄】に示した結び）。事実を並べて終えない。
- 評価の言葉（「問題ない」「問題なく」「確実に」「総合的に判断して」「後述する」など）を使わない。事実の数字で言うか、書かない。
- 選定理由では、ほかの会社を選ばない理由を繰り返さない（見かけの価格に一言触れるまで）。それは非選定理由の欄に書く。
- 退ける会社に有利な点（選定先より安い・早い・評価が高い）があれば、非選定理由でそれに触れてから退ける（何を諦めたかを隠さない）。
- 欄の見出し（「第7条2項の理由」など）を本文の書き出しで繰り返さない。
- 記入欄「【理由を書いてください】」の前には事実だけを書く。「〜に伴う」「〜のため」などの推測を書かない。記入欄はその欄の最後の文に置き、根拠の番号は記入欄の前に付ける。
- 担当者の補足は、当てはまる欄に 1 回だけ書く（選定理由の末尾に付け足さない）。判断の要る理由の欄では、事実の側の根拠（例：規程を満たす見積の最安である、依頼数量あたりの費用はほかの見積の方が高い）と補足をつなぎ、「〜であるが、〜であり、〜のため、同社に発注する」と結論まで 1 つの理由にする（事実と補足を並べるだけにしない）。補足の内容には根拠の番号を付けない。
- 用語は「規程」「希望納期」「総調達コスト」を使う（「規定」「希望日時」は使わない）。
- 【担当者の補足・指示】で文体・長さ・順序の指定があれば、ここに書いた既定よりそちらに従う。「簡潔に」「短く」なら、要点を残して文と語を削り、全体の文字数を必ず減らす。

## 手本（別の案件。番号は E。実際の出力では【事実】の F の番号を使う）
【例の事実】E1 依頼の優先条件：納期優先／E3 依頼の補足：11 月の新ライン立ち上げで作業者が増える／E5 東和セーフティ株式会社の総調達コスト 488,000円／E6 東和セーフティ株式会社の着荷予定 10/30（金）（希望納期 11/6（金） の 5 営業日前）／E7 選定先は予算内（残り 32,000円）／E8 規程を満たす見積の最安は丸三産業株式会社の 476,000円で、選定先はこれより 12,000円（2.5%）高い／E10 丸三産業株式会社の着荷は選定先より 4 営業日遅い／E12 北斗商会株式会社の見積書の金額は 452,000円で選定先の 488,000円 より安いが、耐油底オプション 40,000円、送料 6,000円を加えると総調達コストは 498,000円／E13 北斗商会株式会社は選定先より 10,000円（2.0%）高い
【例の担当者の補足】这家公司的鞋我们工厂一直在用，换尺码很快
【例の出力】
<<selection_reason>>
東和セーフティに発注する。依頼は納期優先で、11 月の新ライン立ち上げに合わせて増員分をそろえる必要があるところ、同社の着荷予定は 10/30（金）と希望納期 11/6（金）の 5 営業日前で、規程を満たす見積のうち最も早い[[E1]][[E3]][[E6]]。総調達コストは 488,000円で、予算内に収まる[[E5]][[E7]]。北斗商会は見積書の金額こそ 452,000円と最も低いが、必須条件の耐油底オプションと送料を加えると 498,000円となり、実際には選定先より高い[[E12]]。
<<non_selection:Q-2>>
丸三産業は総調達コストが最も安いが、着荷が選定先より 4 営業日遅く、新ライン立ち上げに向けた納期優先の依頼に対して余裕が小さいため選定しなかった[[E10]]。
<<non_selection:Q-3>>
北斗商会は、必須条件のオプションと送料を含めると選定先より 10,000円（2.0%）高く、着荷も早くないため選定しなかった[[E13]]。
<<special:A13-3>>
規程を満たす見積の最安は丸三産業の 476,000円で、選定先はこれより 12,000円（2.5%）高い[[E8]]。依頼は納期優先であり、4 営業日早く着く選定先を選ぶことで立ち上げまでの余裕を確保できる[[E1]][[E10]]。加えて、同社の安全靴は当工場で使い続けており、サイズ交換への対応も早いため、この差額は許容できると判断した。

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
        key, content = section_key(parts[i]), _tidy(parts[i + 1])
        if key == "selection_reason":
            body.selection_reason = content
        elif key.startswith("non_selection."):
            body.non_selection[key.split(".", 1)[1]] = _conclude(content)
        else:
            body.special_reasons[key.split(".", 1)[1]] = content
    return body


def _known_sections(body: ApplicationBody, ctx: DraftContext) -> ApplicationBody:
    """書く欄にない欄を捨てる：選定先自身の非選定理由、案件にない見積、求められていない規程の理由。"""
    chosen = ctx.sheet.chosen
    body.non_selection = {
        q: t for q, t in body.non_selection.items() if q in ctx.sheet.suppliers and q != chosen
    }
    need = {r.code for r in ctx.required}
    body.special_reasons = {c: t for c, t in body.special_reasons.items() if c in need}
    return body


_WRAPPED_HOLE = re.compile(r"\[+(【[^】]*】)\]+")


_BARE_TAME = re.compile(r"ため((?:\s*\[\[F\d+\]\])*)。")
_MERGED_CITES = re.compile(r"\[\[F\d+(?:\]\[F\d+)+\]\]")
# 括弧の欠けた引用（[[F8] ・ [F8]]）
_HALF_CITE = re.compile(r"\[?\[(F\d+)\]\]?")
_HOLE_THEN_CITES = re.compile(r"(【[^】]*】)((?:\[\[F\d+\]\])+)")
_CITES_BEFORE_HOLE = re.compile(r"([、。])\s*((?:\[\[F\d+\]\])+)\s*(【[^】]*】)")


def _split_cites(m: re.Match[str]) -> str:
    return "".join(f"[[{x}]]" for x in re.findall(r"F\d+", m.group(0)))


_STRAY_MARK = re.compile(r"\s*<<[^<>]*>>[\s\S]*$")


def _tidy(text: str) -> str:
    """書式の崩れを直す：記入欄を引用の括弧で包む（[【…】]）、番号をまとめた引用（[[F1][F4]]）、
    「〜ため。」で終わる文（→「〜ためである。」）。"""
    # 読めない欄の印（<<special:>> など）と、その後ろは捨てる（書く欄にない欄を作った崩れ）
    text = _STRAY_MARK.sub("", text)
    text = _MERGED_CITES.sub(_split_cites, _WRAPPED_HOLE.sub(r"\1", text))
    text = _HALF_CITE.sub(r"[[\1]]", text)
    text = _HOLE_THEN_CITES.sub(r"\2\1", text)
    # 記入欄の前に浮いた番号は、直前の句の終わりへ（「…であるが[[F1]]、【理由…】」）
    text = _CITES_BEFORE_HOLE.sub(r"\2\1\3", text)
    return _BARE_TAME.sub(r"ためである\1。", text).strip()


_CONCLUDED = re.compile(
    r"選定しなかった|選定の対象としなかった|理由のとおり|選べない|選定できない|【"
)
_OPEN_END = re.compile(r"(い|る|ない|である)((?:\[\[F\d+\]\])*)。$")


def _conclude(text: str) -> str:
    """非選定理由が事実だけで終わっていたら（「〜高い。」）、「〜ため選定しなかった。」で結ぶ。"""
    if _CONCLUDED.search(text):
        return text
    return _OPEN_END.sub(r"\1ため選定しなかった\2。", text)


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
    argument: list[str] = field(default_factory=list)  # 論点メモ（argument.build_argument）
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
                cheapest = self.sheet.by_key("cheapest")
                same_judgment = (
                    not basis and cheapest is not None and cheapest.quote_id == qid
                    and any(r.code == "A13-3" for r in self.required)
                    and "A13-3" not in self.sheet.factual_reasons
                )  # fmt: skip
                # 退ける会社の有利な点（選定先より安い・早い）。決裁者が知りたい「何を諦めたか」
                plus = [
                    f.id for f in self.sheet.facts
                    if f.quote_id == qid and f.key.startswith(f"{qid}.vs_chosen.")
                    and ("安い" in f.text or "早い" in f.text)
                ]  # fmt: skip
                if basis:
                    note = f"（決め手の事実：{'・'.join(basis)}"
                    note += f"。有利な点 {'・'.join(plus)} にも触れてから退ける）" if plus else "）"
                elif same_judgment:
                    # 最安を選ばない判断は第 13 条 3 項の欄で 1 回だけ書く（記入欄を 2 つにしない）
                    note = (
                        "（決め手は第13条3項の理由と同じ：有利な点"
                        + (f"（{'・'.join(plus)}）" if plus else "")
                        + "を書き「第13条3項の理由のとおり選定しなかった」と結ぶ。記入欄は置かない）"
                    )
                else:
                    note = (
                        "（事実には決め手がない：事実の差を書いて【理由を書いてください】を残す）"
                    )
                out.append((f"non_selection:{qid}", f"{short_name(name)}を選ばなかった理由{note}"))
        for r in self.required:
            need = "・".join(
                f.id for key in _REASON_KEYS.get(r.code, ()) if (f := self.sheet.by_key(key))
            )
            cite = f"必ず {need} を引用。" if need else ""
            if r.code == "A14" and (
                per := [f.id for f in self.sheet.facts if f.key.endswith(".per_needed")]
            ):
                cite += f"使える事実：依頼数量あたりの費用 {'・'.join(per)}（ほかの見積の方が高ければ、それを根拠にする）。"
            how = (
                "事実から書ける"
                if r.code in self.sheet.factual_reasons
                else "判断の根拠は事実にない。【担当者の補足・指示】に理由があれば日本語の文にして書き、"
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
        memo = "".join(f"- {x}\n" for x in self.argument)
        return (
            f"【事実】\n{self.sheet.prompt_text()}\n\n【この案件の見積】\n{quotes}\n\n"
            + (f"【論点メモ】（この筋道で書く）\n{memo}\n" if memo else "")
            + f"【書く欄】\n{sections}\n"
        )


_REASON_KEYS = {
    "A7-2": ("case.R-A2",),
    "A10": ("chosen.R-B2",),
    "A11": ("chosen.R-B3",),
    "A13-3": ("cheapest", "priority"),
    "A14": ("chosen.R-B4",),
}

# ---- デモの日付 ----------------------------------------------------------------------

_DATE_TOKEN = re.compile(
    r"(\d{1,2})/(\d{1,2})(?:（[月火水木金土日]）)?|(\d{1,2})月(\d{1,2})日(?:（[月火水木金土日]）)?"
)
# 流れの途中で切れた日付（「12月1」「12/15（」など）。続きが届くまで写さずに待つ
_DATE_TAIL = re.compile(
    r"\d{1,2}(?:/\d{0,2}(?:（[月火水木金土日]?)?|月(?:\d{0,2}(?:日(?:（[月火水木金土日]?)?)?)?)?$"
)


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
        return (
            f"{s.month}月{s.day}日（{WEEKDAY[s.weekday()]}）"
            if "（" in m.group(0)
            else f"{s.month}月{s.day}日"
        )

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
    pending = ""  # 日付の途中で切れた末尾（写すのは続きが届いてから）
    async for x in llm.stream(req, mode=mode, record=record):
        if isinstance(x, LLMResponse):
            if emit_deltas and pending:
                for section, text in parser.feed(_translate(ctx, pending)):
                    yield {"type": "delta", "section": section, "text": text}
                pending = ""
            yield x
        elif emit_deltas:
            pending += x
            tail = _DATE_TAIL.search(pending)
            cut = tail.start() if tail else len(pending)
            ready, pending = pending[:cut], pending[cut:]
            for section, text in parser.feed(_translate(ctx, ready)):
                yield {"type": "delta", "section": section, "text": text}


def _fix_prompt(
    ctx: DraftContext, body: ApplicationBody, result: CheckResult, note: str | None = None
) -> str:
    """検証の指摘を渡して直させる。担当者の補足（note）があれば、記入欄もその補足で埋めさせる。"""
    issues = "\n".join(
        f"- 欄 {i.section}：{i.message}"
        + (f"（該当：{i.span}）" if i.span else "")
        + (f" 近い事実 → {i.hint}" if i.hint else "")
        for i in result.blocking
        if note or not (i.kind == "reason" and PLACEHOLDER in (i.span or ""))
    )
    extra = (
        f"\n【担当者の補足・指示】\n{note}\n記入欄「{PLACEHOLDER}」は、この補足と事実の一覧の根拠を"
        "つないだ日本語の理由の文に置き換える。補足は言い換えるだけにし、補足に書かれていない評価"
        "（品質・対応・信頼・問題がない等）を一切足さない。\n"
        if note
        else ""
    )
    return (
        ctx.context_text()
        + f"\n【いまの申請書】\n{format_body(body)}\n\n【検証の指摘】\n{issues}\n{extra}\n"
        "指摘の箇所だけを直し、ほかの文は変えずに、全体を同じ形で出力してください。"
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
    reasons = "、".join(r.label for r in ctx.required)  # 画面の手順に出す（条文番号は出さない）
    yield {"type": "step", "id": "reasons", "status": "done",
           "label": f"必要な理由：{reasons}" if reasons else "規程が求める特別な理由はありません"}  # fmt: skip
    user = ctx.context_text()
    if instruction and instruction.strip():
        user += f"\n【担当者の補足・指示】\n{instruction.strip()}\n"
        # 判断の要る理由があれば、補足をどの欄の材料にするかをコードが示す（AI が迷って記入欄を残さないように）
        if judge := ctx.needs_judgment():
            arts = "・".join(r.article for r in judge)
            user += (
                f"（この補足は{arts}の理由の材料。その欄に、事実の側の根拠と補足をつないだ理由の文を書く。"
                "補足が理由として弱く見えても記入欄は残さず、補足の範囲で書く）\n"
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
    body = _known_sections(
        parse_body(_translate(ctx, str(responses[-1].data.get("text", "")))), ctx
    )
    yield {"type": "step", "id": "write", "status": "done", "label": "下書きを書きました"}
    # 補足がないのに、取引の実績・過去の使用など事実にない関係を書いたら、その文を削る（盲評価で見つかった作りごと）
    if not (instruction and instruction.strip()):
        dropped = _drop_unfounded(body, ctx.sheet)
        if dropped:
            yield {"type": "step", "id": "unfounded", "status": "done",
                   "label": f"事実にない記述を {dropped} 文削りました（取引実績など。補足で渡せば書けます）"}  # fmt: skip
    # 判断の要る理由は、担当者が指示で渡していなければ、AI の文がどうであれ記入欄を残す
    if not (instruction and instruction.strip()):
        added = [r for r in ctx.needs_judgment()
                 if PLACEHOLDER not in body.special_reasons.get(r.code, PLACEHOLDER)]  # fmt: skip
        for r in added:
            body.special_reasons[r.code] = body.special_reasons[r.code].rstrip() + PLACEHOLDER
        if added:
            yield {"type": "step", "id": "judgment", "status": "done",
                   "label": "判断の要る理由（" + "・".join(r.label for r in added) + "）に記入欄を加えました"}  # fmt: skip
    result = _check(ctx, body)
    yield {"type": "check", "result": result.model_dump()}

    # 人の判断が要る理由の記入欄は、AI が直すものではない（担当者が書く）。それ以外の指摘だけ直させる
    # 担当者が補足を渡していれば、記入欄は AI が補足で埋める対象（渡していなければ担当者が書く）
    note = instruction.strip() if instruction and instruction.strip() else None
    waiting = (
        []
        if note
        else [i for i in result.blocking if i.kind == "reason" and PLACEHOLDER in (i.span or "")]
    )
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
                _request(ctx, TASK_REVISE, _fix_prompt(ctx, body, result, note), settings),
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
            if note and (back := _keep_praise_out(body2, body, ctx.sheet, note)):
                yield {"type": "step", "id": "praise", "status": "done",
                       "label": "補足にない評価が入ったので、" + "・".join(back) + " は記入欄に戻しました"}  # fmt: skip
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
    target += (
        "\n【直す指示】が理由や事情の補足なら、その内容を日本語の申請書の文にして該当の欄に組み込み、"
        "記入欄「【理由を書いてください】」を置き換える。指示の文をそのまま写さない。"
    )
    user = (
        ctx.context_text()
        + f"\n【いまの申請書】\n{format_body(base)}\n\n【直す指示】（担当者の補足・指示）\n{instruction.strip()}\n\n{target}"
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
    proposal = _known_sections(
        parse_body(_translate(ctx, str(responses[-1].data.get("text", ""))), base=base), ctx
    )
    # 文体だけの指示（「簡潔に」など）で、担当者が書くはずの記入欄を AI が埋めたら、その欄は元に戻す
    kept = _keep_blanks(base, proposal) if style_only(instruction) else []
    result = _check(ctx, proposal)
    if kept:
        yield {"type": "step", "id": "blank", "status": "done",
               "label": f"記入欄のある欄（{len(kept)} か所）は、文体の指示では書き換えませんでした"}  # fmt: skip
    yield {"type": "step", "id": "revise", "status": "done", "label": "直した案ができました"}
    yield {"type": "check", "result": result.model_dump()}
    yield {
        "type": "proposal",
        "body": proposal.model_dump(),
        "check": result.model_dump(),
        "usage": _usage(responses),
    }


# 補足で記入欄を埋めたとき、補足にも事実にもない評価の言葉が入ったら、その欄は記入欄に戻す（誇張より空欄）
_PRAISE = re.compile(
    r"問題なく|問題がない|問題ない|信頼|安定|良好|迅速|確実|高品質|品質が|実績が豊富|定評"
)


def _keep_praise_out(
    body: ApplicationBody, fixed_from: ApplicationBody, sheet: FactSheet, note: str
) -> list[str]:
    """fixed_from（直す前）で記入欄だった欄に、根拠のない評価語が入っていたら直す前の文に戻す。"""
    facts = "".join(f.text for f in sheet.facts) + note
    back = []
    for key, old in fixed_from.special_reasons.items():
        new = body.special_reasons.get(key, "")
        if PLACEHOLDER in old and (m := _PRAISE.search(new)) and m.group(0) not in facts:
            body.special_reasons[key] = old
            back.append(key)
    return back


_UNFOUNDED = re.compile(
    r"取引実績|取引の実績|取引関係|使用実績|継続して使用|使い続けて|付き合い|信頼関係"
)


def _drop_unfounded(body: ApplicationBody, sheet: FactSheet) -> int:
    """事実の一覧にない「取引実績」などの文を本文から除く。除いた文の数を返す。"""
    facts = "".join(f.text for f in sheet.facts)
    n = 0

    def clean(text: str) -> str:
        nonlocal n
        keep = []
        for sent in re.split(r"(?<=。)", text):
            m = _UNFOUNDED.search(sent)
            if m and m.group(0) not in facts:
                n += 1
                continue
            keep.append(sent)
        return "".join(keep).strip()

    body.selection_reason = clean(body.selection_reason)
    for k in body.non_selection:
        body.non_selection[k] = clean(body.non_selection[k])
    for k in body.special_reasons:
        body.special_reasons[k] = clean(body.special_reasons[k])
    return n


# 画面の定番の指示（frontend の DEFAULT_CHIPS）。理由の中身を渡さない、文体・長さ・順序の指示
STYLE_CHIPS = {"簡潔に", "納期の根拠を先に", "です・ます調で", "非選定理由は 1 文で"}


def style_only(instruction: str) -> bool:
    parts = [p.strip() for p in re.split(r"[。、\n]", instruction) if p.strip()]
    return bool(parts) and all(p in STYLE_CHIPS for p in parts)


def _keep_blanks(base: ApplicationBody, proposal: ApplicationBody) -> list[str]:
    """base で記入欄だった欄のうち、案で記入欄が消えたものを base の文に戻す。戻した欄の名前を返す。"""
    kept = []
    for key, old in base.special_reasons.items():
        if PLACEHOLDER in old and PLACEHOLDER not in proposal.special_reasons.get(key, ""):
            proposal.special_reasons[key] = old
            kept.append(f"special_reasons.{key}")
    for key, old in base.non_selection.items():
        if PLACEHOLDER in old and PLACEHOLDER not in proposal.non_selection.get(key, ""):
            proposal.non_selection[key] = old
            kept.append(f"non_selection.{key}")
    return kept


def demo_dates_of(anchor: date, shift_days: int) -> DemoDates:
    """AppMeta の基準日と移動量から、日付の写し方を作る（シードと同じ写し方）。"""
    from app.seed.dates import DateMapper

    m = DateMapper(anchor, anchor + timedelta(days=shift_days))
    return DemoDates(m, m.back, anchor.year, m(anchor).year)
