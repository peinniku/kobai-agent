"""マスタの編集（docs/m6_operations.md §7）：保存の前に、進行中の案件の判定への影響を見せる。

判定は保存せず毎回計算しているので、マスタを直すと進行中の案件の判定が変わる。
影響は「変更を当てた状態で判定し直し、元に戻す」（セーブポイントの中で行い、ロールバック）で求める。
決裁済みの案件は、決裁した時点の判定（Application.snapshot）を見せるので変わらない。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.domain.rules import RULE_BY_ID
from app.models import (
    BudgetAccount,
    Case,
    CaseEvent,
    Category,
    MasterChange,
    Product,
    Supplier,
    User,
)
from app.modules.cases.evaluation import build_input, safe_evaluate

Kind = Literal["supplier", "product", "budget"]
CLOSED = ("approved", "withdrawn", "out_of_scope")
RESULT = {"pass": "合格", "warn": "要確認", "fail": "不適合", "missing": "情報不足", "out_of_scope": "対象外",
          "na": "対象外"}  # fmt: skip


class MasterError(Exception):
    pass


@dataclass
class Diff:
    field: str
    label: str
    before: Any
    after: Any
    text: str  # 「取引状態：取引中 → 停止」


@dataclass
class Impact:
    case_no: str
    title: str
    lines: list[str] = field(default_factory=list)


def _yen(n: int | None) -> str:
    return "なし" if n is None else f"{n:,} 円"


async def _target(db: AsyncSession, kind: Kind, key: str) -> Any:
    # 影響を求めた後（セーブポイントのロールバックで期限切れになった後）でも読み直せるよう、いつも DB から取り直す
    if kind == "supplier":
        obj = await db.get(Supplier, key, populate_existing=True)
    elif kind == "product":
        obj = await db.get(Product, key, populate_existing=True)
    else:
        from app.modules.meta import demo_meta

        fy = (await demo_meta(db)).fiscal_year
        obj = await db.scalar(
            select(BudgetAccount).where(BudgetAccount.fiscal_year == fy, BudgetAccount.name == key)
            .execution_options(populate_existing=True)
        )  # fmt: skip
    if obj is None:
        raise MasterError("見つかりません")
    return obj


async def diffs(db: AsyncSession, kind: Kind, key: str, changes: dict[str, Any]) -> list[Diff]:
    """直そうとしている値と、いまの値の違い（変わらない項目は出さない）。値の形もここで確かめる。"""
    obj = await _target(db, kind, key)
    out: list[Diff] = []
    if kind == "supplier":
        s: Supplier = obj
        if "status" in changes and changes["status"] != s.status:
            if changes["status"] not in ("active", "suspended"):
                raise MasterError("取引状態は「取引中」か「停止」です")
            label = {"active": "取引中", "suspended": "停止"}
            out.append(Diff("status", "取引状態", s.status, changes["status"],
                            f"取引状態：{label[s.status]} → {label[changes['status']]}"))  # fmt: skip
        if "contact_name" in changes and changes["contact_name"].strip() != s.contact_name:
            v = changes["contact_name"].strip()
            if not v:
                raise MasterError("担当者の名前を入れてください")
            out.append(
                Diff("contact_name", "担当者", s.contact_name, v, f"担当者：{s.contact_name} → {v}")
            )
        if "contact_email" in changes and changes["contact_email"].strip() != s.contact_email:
            v = changes["contact_email"].strip()
            if "@" not in v or not v.endswith(".example.jp"):
                raise MasterError(
                    "メールは *.example.jp のアドレスにしてください（デモは外へ送らないため）"
                )
            out.append(
                Diff(
                    "contact_email",
                    "メール",
                    s.contact_email,
                    v,
                    f"メール：{s.contact_email} → {v}",
                )
            )
        if "categories" in changes:
            now = sorted(c.code for c in s.categories)
            new = sorted(set(changes["categories"]))
            if now != new:
                names = {c.code: c.name for c in (await db.scalars(select(Category))).all()}
                if any(c not in names for c in new) or not new:
                    raise MasterError("取扱品類を 1 つ以上、マスタにあるものから選んでください")
                out.append(Diff("categories", "取扱品類", now, new,
                                f"取扱品類：{'・'.join(names[c] for c in now)} → {'・'.join(names[c] for c in new)}"))  # fmt: skip
    elif kind == "product":
        p: Product = obj
        if (
            "standard_unit_price" in changes
            and changes["standard_unit_price"] != p.standard_unit_price
        ):
            v = changes["standard_unit_price"]
            if v is not None and (not isinstance(v, int) or v <= 0):
                raise MasterError("標準単価は 1 円以上の整数か、なし（空）にしてください")
            out.append(Diff("standard_unit_price", "標準単価", p.standard_unit_price, v,
                            f"{p.name} の標準単価：{_yen(p.standard_unit_price)} → {_yen(v)}"))  # fmt: skip
    else:
        b: BudgetAccount = obj
        v = changes.get("annual_amount")
        if v is not None and v != b.annual_amount:
            if not isinstance(v, int) or v <= 0:
                raise MasterError("年間予算は 1 円以上の整数にしてください")
            out.append(Diff("annual_amount", "年間予算", b.annual_amount, v,
                            f"{b.name} の年間予算：{_yen(b.annual_amount)} → {_yen(v)}"))  # fmt: skip
    return out


async def _put(db: AsyncSession, kind: Kind, key: str, ds: list[Diff]) -> None:
    obj = await _target(db, kind, key)
    for d in ds:
        if d.field == "categories":
            cats = (await db.scalars(select(Category).where(Category.code.in_(d.after)))).all()
            obj.categories = list(cats)
        else:
            setattr(obj, d.field, d.after)
            if d.field == "status":
                obj.suspended_since = clock.today() if d.after == "suspended" else None
    await db.flush()


async def _summaries(db: AsyncSession) -> dict[str, tuple[str, dict[str, Any]]]:
    """進行中の案件ごとの判定の要約：推薦と、見積ごとの規程の結果。"""
    out: dict[str, tuple[str, dict[str, Any]]] = {}
    for case in (
        await db.scalars(select(Case).where(Case.status.not_in(CLOSED)).order_by(Case.case_no))
    ).all():
        c, _ = await build_input(db, case)
        ev = safe_evaluate(c, clock.today())
        names = {
            q.id: c.suppliers[q.supplier].name if q.supplier in c.suppliers else q.supplier
            for q in c.quotes
        }
        r = ev.recommendation
        out[case.case_no] = (case.title, {
            "rec": (names.get(r.quote_id or ""), r.total, r.hold),
            "findings": {qid: (names[qid], {k: f.result for k, f in e.findings.items()})
                         for qid, e in ev.quotes.items()},
        })  # fmt: skip
    return out


def _compare(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for qid, (name, res) in before["findings"].items():
        new = after["findings"].get(qid, (name, {}))[1]
        for rule, was in res.items():
            if new.get(rule) and new[rule] != was:
                title = RULE_BY_ID[rule].title if rule in RULE_BY_ID else rule
                lines.append(
                    f"{name}の{title}：{RESULT.get(was, was)} → {RESULT.get(new[rule], new[rule])}"
                )
    (bn, bt, bh), (an, at, ah) = before["rec"], after["rec"]
    if (bn, bt, bh) != (an, at, ah):

        def rec(n: str | None, t: int | None, h: bool) -> str:
            return "保留" if h or not n else f"{n}（{t:,} 円）" if t is not None else n

        lines.append(f"推薦：{rec(bn, bt, bh)} → {rec(an, at, ah)}")
    return lines


async def impact(db: AsyncSession, kind: Kind, key: str, ds: list[Diff]) -> list[Impact]:
    """変更を当てた状態で判定し直し、判定・推薦が変わる進行中の案件を返す（データは元に戻す）。"""
    if kind == "budget" or not ds:
        return []  # 予算の判定（第 12 条）は依頼書の予算額で行うので、科目の年間予算では変わらない
    before = await _summaries(db)
    sp = await db.begin_nested()
    try:
        await _put(db, kind, key, ds)
        after = await _summaries(db)
    finally:
        await sp.rollback()
    out = []
    for no, (title, b) in before.items():
        lines = _compare(b, after[no][1]) if no in after else []
        if lines:
            out.append(Impact(no, title, lines))
    return out


async def apply(
    db: AsyncSession, kind: Kind, key: str, changes: dict[str, Any], reason: str, user: User
) -> tuple[list[Diff], list[Impact]]:
    if not reason.strip():
        raise MasterError("変える理由を書いてください")
    ds = await diffs(db, kind, key, changes)
    if not ds:
        raise MasterError("変わる項目がありません")
    imp = await impact(db, kind, key, ds)
    await _put(db, kind, key, ds)
    affected = [i.case_no for i in imp]
    for d in ds:
        db.add(MasterChange(kind=kind, key=key, field=d.field, before=d.before, after=d.after,
                            reason=reason.strip(), user_id=user.id, affected=affected))  # fmt: skip
    label = "・".join(d.text for d in ds)
    for i in imp:
        case = await db.scalar(select(Case).where(Case.case_no == i.case_no))
        assert case is not None
        db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="master.changed",
                         data={"label": label, "reason": reason.strip(), "lines": i.lines}))  # fmt: skip
    await db.flush()
    return ds, imp
