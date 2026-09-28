"""申請書の検証（R-D1、第 17 条。docs/m4_application.md §4）。コードだけで行う。

- 数字・日付：本文のすべてを抜き出し、事実の一覧にあるかを確かめる。ないものは提出を止める。
- 社名：この案件の見積にない取引先の名前が出てきたら止める。
- 引用：[[F3]] の番号が事実の一覧にあるか。数字が引用した事実のものでなければ注意する。
- 必要な理由：必要な理由ごとに欄があり、決められた事実を引用しているか。
- 非選定理由：選ばなかった見積すべてに段落があるか。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel

from app.application.facts import Fact, FactSheet, short_name
from app.domain.rules import RequiredReason

CITE = re.compile(r"\[\[(F\d+)\]\]")


class ApplicationBody(BaseModel):
    """申請書の文章の部分（AI・人が書く）。「一 選定の内容」はコードが事実から描く。"""

    selection_reason: str = ""
    non_selection: dict[str, str] = {}  # 見積 id → 段落
    special_reasons: dict[str, str] = {}  # 必要な理由のコード（A13-3 など）→ 段落


class CheckIssue(BaseModel):
    section: str  # selection_reason / non_selection.Q-0512-02 / special_reasons.A13-3
    kind: Literal[
        "number",
        "date",
        "name",
        "citation",
        "reason",
        "section",
        "uncited",
        "mismatch",
        "claim",
        "language",
    ]
    severity: Literal["block", "note"]
    message: str
    span: str | None = None  # 本文の該当箇所
    hint: str | None = None  # 近い事実


class CheckResult(BaseModel):
    ok: bool
    issues: list[CheckIssue]
    numbers: int  # 確かめた数字・日付の数
    names: int  # 確かめた社名の数

    @property
    def blocking(self) -> list[CheckIssue]:
        return [i for i in self.issues if i.severity == "block"]


CLAIM = re.compile(
    r"(?:承認|了承|合意|決裁|許可)(?:を得て|を得た|を得ている|済み|済|されて|された|をいただ)"
)

# 申請書は日本語で出す。担当者が中国語・英語で補足しても、本文にそのまま入れない
ENGLISH_RUN = re.compile(r"[A-Za-z]+(?:[ ,'’-]+[A-Za-z]+){4,}")


def _jis(ch: str) -> bool:
    try:
        ch.encode("euc_jp")
        return True
    except UnicodeEncodeError:
        return False


def foreign_spans(text: str) -> list[str]:
    """日本語の文書に使わない文字（JIS にない簡体字・ハングルなど）を含む句と、英語の文。"""
    plain = CITE.sub("", text)
    out = [
        seg.strip()
        for seg in re.split(r"[。、，,．\n]", plain)
        if seg.strip() and not all(_jis(ch) for ch in seg)
    ]
    out += [m.group(0) for m in ENGLISH_RUN.finditer(plain)]
    return out


# 必要な理由ごとに、引用していなければならない事実（FactSheet の key）
REASON_FACTS: dict[str, tuple[str, ...]] = {
    "A7-2": ("case.R-A2",),
    "A10": ("chosen.R-B2",),
    "A11": ("chosen.R-B3",),
    "A13-3": ("cheapest",),
    "A14": ("chosen.R-B4",),
}

# ---- 数字と日付の抜き出し ------------------------------------------------------------

_ARTICLE = re.compile(r"第\s*\d+\s*条(?:\s*\d+\s*項)?(?:\s*[一二三四五六七八九]+)?")
_CODE = re.compile(r"[A-Z]{2,}-\d{4}-\d{4}|Q-\d{4}-\d{2}|R-[A-D]\d")
_DATE = re.compile(r"(?:(\d{4})\s*年\s*)?(\d{1,2})\s*(?:月\s*(\d{1,2})\s*日|/\s*(\d{1,2}))")
_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)(\s*万)?")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


def _clean(s: str) -> str:
    """引用の印・条文番号・案件番号など、照合しない数字を消す。"""
    s = CITE.sub(" ", _norm(s))
    s = _ARTICLE.sub(" ", s)
    return _CODE.sub(" ", s)


def dates_of(s: str) -> list[tuple[int, int, str]]:
    out = []
    for m in _DATE.finditer(_clean(s)):
        month = int(m.group(2))
        day = int(m.group(3) or m.group(4))
        if 1 <= month <= 12 and 1 <= day <= 31:
            out.append((month, day, m.group(0)))
    return out


def numbers_of(s: str) -> list[tuple[float, str]]:
    text = _DATE.sub(" ", _clean(s))
    out = []
    for m in _NUM.finditer(text):
        raw = m.group(1).replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        if m.group(2):  # 「222 万円」
            v *= 10_000
        out.append((v, m.group(0).strip()))
    return out


def _values(facts: Iterable[Fact]) -> tuple[set[float], set[tuple[int, int]]]:
    nums: set[float] = set()
    days: set[tuple[int, int]] = set()
    for f in facts:
        nums |= {v for v, _ in numbers_of(f.text)}
        days |= {(m, d) for m, d, _ in dates_of(f.text)}
    return nums, days


def _near(sheet: FactSheet, value: float) -> str | None:
    """同じ桁の数字を含む事実（「F7 は 40,000 円」のように直し方を示す）。"""
    best: tuple[float, Fact] | None = None
    for f in sheet.facts:
        for v, _ in numbers_of(f.text):
            if value and v and 0.5 <= v / value <= 2:
                d = abs(v - value)
                if best is None or d < best[0]:
                    best = (d, f)
    return f"{best[1].id}：{best[1].text}" if best else None


# ---- 検証 -------------------------------------------------------------------------


def _sections(body: ApplicationBody) -> list[tuple[str, str]]:
    out = [("selection_reason", body.selection_reason)]
    out += [(f"non_selection.{k}", v) for k, v in body.non_selection.items()]
    out += [(f"special_reasons.{k}", v) for k, v in body.special_reasons.items()]
    return out


def check(
    body: ApplicationBody,
    sheet: FactSheet,
    required: list[RequiredReason],
    all_supplier_names: Iterable[str],
) -> CheckResult:
    issues: list[CheckIssue] = []
    all_nums, all_days = _values(sheet.facts)
    case_names = {short_name(n) for n in sheet.suppliers.values()}
    others = {short_name(n) for n in all_supplier_names} - case_names
    counted_numbers = counted_names = 0

    for section, text in _sections(body):
        for sentence in [x for x in re.split(r"(?<=[。！？\n])", text) if x.strip()]:
            cited_ids = CITE.findall(sentence)
            cited = [f for fid in cited_ids if (f := sheet.get(fid))]
            for fid in cited_ids:
                if sheet.get(fid) is None:
                    issues.append(CheckIssue(section=section, kind="citation", severity="block",
                                             message=f"根拠の番号 {fid} は事実の一覧にありません", span=f"[[{fid}]]"))  # fmt: skip
            c_nums, c_days = _values(cited)
            nums, days = numbers_of(sentence), dates_of(sentence)
            counted_numbers += len(nums) + len(days)
            for v, raw in nums:
                if v not in all_nums:
                    issues.append(CheckIssue(section=section, kind="number", severity="block",
                                             message=f"「{raw}」は事実の一覧にない数字です", span=raw,
                                             hint=_near(sheet, v)))  # fmt: skip
                elif cited and v not in c_nums:
                    issues.append(CheckIssue(section=section, kind="mismatch", severity="note",
                                             message=f"「{raw}」は引用した事実にない数字です（別の事実の数字）", span=raw))  # fmt: skip
            for m, d, raw in days:
                if (m, d) not in all_days:
                    issues.append(CheckIssue(section=section, kind="date", severity="block",
                                             message=f"「{raw}」は事実の一覧にない日付です", span=raw))  # fmt: skip
                elif cited and (m, d) not in c_days:
                    issues.append(CheckIssue(section=section, kind="mismatch", severity="note",
                                             message=f"「{raw}」は引用した事実にない日付です", span=raw))  # fmt: skip
            if (nums or days) and not cited_ids:
                issues.append(CheckIssue(section=section, kind="uncited", severity="note",
                                         message="数字のある文に根拠の番号がありません",
                                         span=sentence.strip()[:40]))  # fmt: skip
            plain = _norm(sentence)
            for name in others:
                if name and name in plain:
                    issues.append(CheckIssue(section=section, kind="name", severity="block",
                                             message=f"「{name}」はこの案件の見積にない取引先です", span=name))  # fmt: skip
            counted_names += sum(1 for n in case_names if n and n in plain)
            # 決裁はこの申請書の後。承認・合意を得たとは書けない（AI が判断の理由を作る典型）
            for m in CLAIM.finditer(sentence):
                issues.append(CheckIssue(section=section, kind="claim", severity="block",
                                         message=f"「{m.group(0)}」：決裁の前に、承認や合意を得たとは書けません", span=m.group(0)))  # fmt: skip

    for section, text in _sections(body):
        for span in foreign_spans(text):
            issues.append(CheckIssue(section=section, kind="language", severity="block",
                                     message=f"「{span}」は日本語ではありません。日本語の文に直してください", span=span))  # fmt: skip

    # 記入欄が残っていないか（定型文の「【理由を書いてください】」など）
    for section, text in _sections(body):
        if "【" in text and "】" in text:
            span = text[text.index("【") : text.index("】") + 1]
            issues.append(CheckIssue(section=section, kind="reason", severity="block",
                                     message="記入欄が残っています。理由を書いてください", span=span))  # fmt: skip

    # 欄がそろっているか
    if not body.selection_reason.strip():
        issues.append(CheckIssue(section="selection_reason", kind="section", severity="block",
                                 message="選定理由がありません"))  # fmt: skip
    for qid, name in sheet.suppliers.items():
        if qid == sheet.chosen:
            continue
        text = body.non_selection.get(qid, "")
        if not text.strip():
            issues.append(CheckIssue(section=f"non_selection.{qid}", kind="section", severity="block",
                                     message=f"{short_name(name)}の非選定理由がありません"))  # fmt: skip
        elif not any((f := sheet.get(fid)) and f.quote_id == qid for fid in CITE.findall(text)):
            issues.append(CheckIssue(section=f"non_selection.{qid}", kind="uncited", severity="note",
                                     message=f"{short_name(name)}の事実を引用していません"))  # fmt: skip
    for r in required:
        text = body.special_reasons.get(r.code, "")
        section = f"special_reasons.{r.code}"
        if not text.strip():
            issues.append(CheckIssue(section=section, kind="reason", severity="block",
                                     message=f"{r.article}の理由がありません（{r.label}）"))  # fmt: skip
            continue
        cited_keys = {f.key for fid in CITE.findall(text) if (f := sheet.get(fid))}
        for key in REASON_FACTS.get(r.code, ()):
            fact = sheet.by_key(key)
            if fact and key not in cited_keys:
                issues.append(CheckIssue(section=section, kind="reason", severity="block",
                                         message=f"{r.article}の理由に、根拠の {fact.id}（{fact.text[:30]}…）を引用してください"))  # fmt: skip

    return CheckResult(
        ok=not any(i.severity == "block" for i in issues),
        issues=issues,
        numbers=counted_numbers,
        names=counted_names,
    )
