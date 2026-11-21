"""背景案件（docs/domain/05_cases.md、docs/m6_operations.md §4）。

一覧・ホーム・監査・購買課の状況を埋めるための、過去 3 か月の案件。正解評価には使わない。
- 承認済みは、見積の数字（原本なし）・申請書（定型文）・決裁の段・経過を持つ。判定は承認した日で計算する
- 差し戻しを経て承認されたもの、受付のまま・見積回収中（回答期限切れ）のものも少し混ぜる
- 基準案件と同じ部門 × 品類は使わない（分割発注の判定 R-A4 を基準案件に効かせないため）。
  背景案件どうしでも、同じ部門 × 品類は 31 日以上あける

日付は基準日の世界で決め、シードの日付写し（DateMapper）でデモの日付へ移す。
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import make_msgid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.agent import DraftContext
from app.application.argument import build_argument
from app.application.facts import build_facts
from app.application.template import template_draft
from app.application.verify import check
from app.core.config import get_settings
from app.domain.calendar import add_business_days
from app.domain.loader import World
from app.domain.schema import CaseFile, Quote
from app.models import (
    Application,
    ApplicationVersion,
    ApprovalStep,
    ApprovalTier,
    Case,
    CaseEvent,
    CaseQuote,
    CaseRequirement,
    MailMessage,
    Rfq,
    Supplier,
    User,
)
from app.modules.cases.evaluation import build_input, evaluation_out, safe_evaluate

SEED = 20261011

REQUIREMENT = {
    "IT-PC": "メーカー保証 3 年", "IT-PER": "Windows 11 で使えること", "OA": "メーカー純正品",
    "FUR": "組立・設置込み", "OFS": "グリーン購入法適合品", "PKG": "JIS 規格品",
    "PPE": "JIS 規格適合品", "TOOL": "国内メーカー品",
}  # fmt: skip


@dataclass(frozen=True)
class Spec:
    department: str
    product: str
    quantity: int
    days_ago: int  # 基準日から何日前に受け付けたか
    outcome: (
        str  # approved / returned（差し戻しを経て承認）/ pending（承認待ち）/ received / collecting
    )
    title: str


SPECS = [
    Spec("D-AC", "P-6002", 30, 88, "approved", "PPC 用紙 A4（経理課）"),
    Spec("D-PC", "P-7002", 12, 85, "approved", "切削油 18L（第 2 ライン）"),
    Spec("D-QA", "P-1005", 6, 82, "returned", "検査記録用タブレット"),
    Spec("D-GA", "P-5003", 10, 80, "approved", "トナーカートリッジ（総務課の複合機）"),
    Spec("D-IS", "P-2002", 8, 76, "approved", "片袖デスク（情報システム課の増員）"),
    Spec("D-PC", "P-4003", 120, 73, "approved", "耐切創手袋 L"),
    Spec("D-AC", "P-1004", 15, 70, "approved", "ワイヤレスキーボード・マウス"),
    Spec("D-QA", "P-7001", 6, 66, "approved", "電動ドライバー（治具の調整用）"),
    Spec("D-GA", "P-1001", 6, 63, "approved", "ノート PC（総務課の入替）"),
    Spec("D-IS", "P-5002", 4, 60, "approved", "A4 モノクロプリンター"),
    Spec("D-PC", "P-7003", 40, 50, "approved", "ウエス 10kg"),
    Spec("D-AC", "P-2003", 6, 52, "returned", "スチール書庫（決算書類の保管）"),
    Spec("D-QA", "P-6003", 40, 48, "approved", "フラットファイル（検査記録）"),
    Spec("D-GA", "P-1003", 12, 45, "approved", "USB-C ドッキングステーション"),
    Spec("D-PC", "P-1005", 10, 42, "approved", "現場端末用タブレット"),
    Spec("D-IS", "P-6002", 20, 38, "approved", "PPC 用紙 A4（情報システム課）"),
    Spec("D-QA", "P-5003", 8, 34, "approved", "トナーカートリッジ（品質保証課）"),
    Spec("D-AC", "P-6003", 30, 30, "approved", "フラットファイル（経理課）"),
    Spec("D-GA", "P-5002", 3, 26, "returned", "A4 モノクロプリンター（受付用）"),
    Spec("D-PC", "P-4002", 150, 22, "approved", "保護メガネ（曇り止め）"),
    Spec("D-QA", "P-1001", 25, 18, "approved", "ノート PC（品質保証課の一斉入替）"),
    Spec("D-PC", "P-7001", 8, 14, "collecting", "電動ドライバー 18V（増設ライン）"),
    # 決裁者が開いてすぐ確かめられるよう、承認待ちを 2 件（調達部長・購買課長）
    Spec("D-QA", "P-2002", 4, 10, "pending", "片袖デスク（品質保証課の増員）"),
    Spec("D-AC", "P-1001", 6, 9, "pending", "ノート PC（経理課の入替）"),
    Spec("D-IS", "P-5003", 12, 4, "received", "トナーカートリッジ（情報システム課）"),
    Spec("D-AC", "P-1002", 6, 3, "received", "24 インチモニター（経理課）"),
]

RETURN_COMMENT = "非選定理由に、総調達コストの差額を書き添えてください"


def check_specs(world: World, specs: list[Spec]) -> None:
    """基準案件と同じ部門 × 品類を使わない。背景案件どうしは 31 日以上あける。"""
    cat = {p.code: p.category for p in world.catalog.products}
    base = {(c.department, c.request.category) for c in world.cases}
    last: dict[tuple[str, str], int] = {}
    for s in sorted(specs, key=lambda x: -x.days_ago):
        key = (s.department, cat[s.product])
        assert key not in base, f"基準案件と重なる部門×品類 {key}"
        assert key not in last or last[key] - s.days_ago >= 31, f"31 日以内に同じ部門×品類 {key}"
        last[key] = s.days_ago


def _case_numbers(specs: list[Spec], taken: set[str]) -> list[str]:
    """古いものから REQ-2026-0420 以降、最近のもの（受付・回収中）は基準案件の間の空き番号。"""
    out, n, recent = [], 420, [538, 539, 540, 542, 543]
    for s in specs:
        if s.outcome in ("received", "collecting"):
            while f"REQ-2026-{recent[0]:04d}" in taken:
                recent.pop(0)
            no = f"REQ-2026-{recent.pop(0):04d}"
        else:
            no = f"REQ-2026-{n:04d}"
            n += 1
        taken.add(no)
        out.append(no)
    return out


async def seed_background(
    session: AsyncSession,
    world: World,
    d: Callable[[date], date],
    users: dict[str, User],
    at: Callable[[date, int], datetime],
) -> int:
    check_specs(world, SPECS)
    rng = random.Random(SEED)
    anchor = world.company.anchor
    products = {p.code: p for p in world.catalog.products}
    cats = {c.code: c for c in world.catalog.categories}
    requester = {u.department: u.login for u in world.company.users if u.role == "requester"}
    suppliers = [s for s in world.suppliers if s.status == "active"]
    db_sups = {s.code: s for s in (await session.scalars(select(Supplier))).all()}
    tiers = {t.tier: t.approver_id for t in (await session.scalars(select(ApprovalTier))).all()}
    order = sorted(SPECS, key=lambda s: -s.days_ago)
    numbers = _case_numbers(order, {c.case_no for c in world.cases})

    for i, (s, case_no) in enumerate(zip(order, numbers, strict=True)):
        p = products[s.product]
        std = p.standard_unit_price or 10_000
        created = add_business_days(anchor - timedelta(days=s.days_ago), 0)
        buyer = ("mizuno", "kitamura")[i % 2]
        amount = std * s.quantity
        case = Case(
            case_no=case_no, title=s.title,
            status={"received": "received", "collecting": "collecting", "pending": "pending_approval"}.get(s.outcome, "approved"),
            department_code=s.department, requester_id=users[requester[s.department]].id,
            buyer_id=users[buyer].id, created_on=d(created), product_code=p.code, category_code=p.category,
            quantity=s.quantity, unit=p.unit, desired_date=d(add_business_days(created, 25)),
            delivery_location="本社" if s.department != "D-PC" else "静岡工場",
            budget_account=cats[p.category].budget_account, budget_amount=round(amount * 1.15, -3),
            estimated_unit_price=std, priorities=[], note=None, is_demo_fixture=False,
            requirements=[CaseRequirement(key="req1", text=REQUIREMENT[p.category], position=0)],
        )  # fmt: skip
        session.add(case)
        await session.flush()
        events = [
            CaseEvent(case_id=case.id, at=at(d(created), 9), actor_id=case.requester_id,
                      type="case.requested", data={}),
            CaseEvent(case_id=case.id, at=at(d(created), 11), actor_id=users["okada"].id,
                      type="case.assigned", data={"buyer": buyer}),
        ]  # fmt: skip
        session.add_all(events)
        if s.outcome == "received":
            continue

        # 見積の依頼と回答
        cands = [x for x in suppliers if p.category in x.categories]
        need = 1 if amount < 100_000 else 2 if amount < 500_000 else 3
        chosen = sorted(cands, key=lambda x: rng.random())[: max(need, min(len(cands), need + 1))]
        rfq_day = add_business_days(created, 1)
        if s.outcome == "collecting":
            due = add_business_days(rfq_day, 5)
            for x in chosen:
                sup = db_sups[x.code]
                mail = MailMessage(
                    direction="out", kind="rfq", status="sent", case_id=case.id, supplier_code=x.code,
                    from_addr=users[buyer].email, to_addr=sup.contact_email,
                    subject=f"[{case_no}] お見積りのお願い（{p.name} {s.quantity} {p.unit}）",
                    body="（過去の案件のため本文は省略）", sent_at=at(d(rfq_day), 10),
                    created_by=users[buyer].id, message_id=make_msgid(domain=get_settings().mail_domain),
                )  # fmt: skip
                session.add(mail)
                await session.flush()
                session.add(Rfq(case_id=case.id, supplier_code=x.code, mail_id=mail.id,
                                sent_at=at(d(rfq_day), 10), due_on=d(due)))  # fmt: skip
            session.add(CaseEvent(case_id=case.id, at=at(d(rfq_day), 10), actor_id=users[buyer].id,
                                  type="rfq.sent", data={"suppliers": [x.code for x in chosen],
                                                         "due_on": d(due).isoformat()}))  # fmt: skip
            continue

        issued = add_business_days(created, 3)
        for k, x in enumerate(chosen, start=1):
            unit = round(std * rng.uniform(0.93, 1.06) / 10) * 10
            ship = rng.choice([None, None, 1100, 1650, 2200])
            arrival = add_business_days(created, rng.randint(12, 20))
            q = Quote.model_validate({
                "id": f"Q-{case_no[-4:]}-{k:02d}", "supplier": x.code, "format": x.quote_format,
                "channel": "mail", "quote_no": f"{x.code[-3:]}-{case_no[-4:]}-{k}",
                "issued_on": d(issued), "valid_until": d(issued + timedelta(days=30)),
                "lines": [{"description": p.name, "unit_price": unit, "quantity": s.quantity,
                           "amount": unit * s.quantity}],
                "stated_subtotal": unit * s.quantity,
                "shipping": {"mode": "included"} if ship is None else {"mode": "separate", "amount": ship},
                "delivery": {"kind": "arrival", "date": d(arrival)},
                "requirements": {"req1": "base"},
            })  # fmt: skip
            session.add(CaseQuote(
                case_id=case.id, key=q.id, supplier_code=x.code, status="active",
                received_at=at(d(issued), 14), data=q.model_dump(mode="json", exclude={"document"}),
                provenance={},
            ))  # fmt: skip
            session.add(CaseEvent(case_id=case.id, at=at(d(issued), 15), actor_id=users[buyer].id,
                                  type="quote.confirmed", data={"quote": q.id}))  # fmt: skip
        await session.flush()

        # 申請書と決裁（判定は提出した日で）
        submitted = add_business_days(issued, 2)
        await session.refresh(case, ["requirements", "product", "department"])
        ci, _ = await build_input(session, case)
        ev = safe_evaluate(ci, d(submitted))
        rec = ev.recommendation.quote_id
        assert rec is not None, f"{case_no} に推薦が出ません"
        sheet = build_facts(ci, ev)
        ctx = DraftContext(sheet, ev.required_reasons, [x.name for x in db_sups.values()],
                           None, build_argument(ev, sheet, ev.required_reasons))  # fmt: skip
        body = template_draft(ctx.sheet, ctx.required)
        result = check(body, ctx.sheet, ctx.required, ctx.all_supplier_names)
        route = [{"tier": t, "approver_id": tiers[t]} for t in ev.approval_route]
        app = Application(case_id=case.id, status="approved", quote_key=rec, route=route,
                          step=len(route) - 1)  # fmt: skip
        session.add(app)
        await session.flush()
        case.selected_quote_key = rec
        session.add(CaseEvent(case_id=case.id, at=at(d(add_business_days(issued, 1)), 10),
                              actor_id=users[buyer].id, type="application.started",
                              data={"quote": rec}))  # fmt: skip

        fixed = {"application_id": app.id, "body": body.model_dump(), "author_kind": "template",
                 "author_id": None, "instruction": None, "check": result.model_dump(),
                 "acknowledged": [], "facts_hash": sheet.digest()}  # fmt: skip

        def version(n: int, day: date, fixed: dict[str, object] = fixed) -> ApplicationVersion:
            return ApplicationVersion(number=n, created_at=at(d(day), 16), **fixed)

        day = submitted
        v = version(1, day)
        session.add(v)
        await session.flush()
        session.add(CaseEvent(case_id=case.id, at=at(d(day), 17), actor_id=users[buyer].id,
                              type="application.submitted",
                              data={"version": 1, "amount": ev.decision_amount,
                                    "route": ev.approval_route}))  # fmt: skip
        if s.outcome == "returned":
            day = add_business_days(day, 1)
            first = route[0]
            session.add(ApprovalStep(application_id=app.id, version_id=v.id, step=0, tier=first["tier"],
                                     approver_id=first["approver_id"], result="returned",
                                     comment=RETURN_COMMENT, targets=[{"section": "non_selection"}],
                                     at=at(d(day), 11)))  # fmt: skip
            session.add(CaseEvent(case_id=case.id, at=at(d(day), 11), actor_id=first["approver_id"],
                                  type="approval.returned",
                                  data={"tier": first["tier"], "comment": RETURN_COMMENT}))  # fmt: skip
            day = add_business_days(day, 1)
            v = version(2, day)
            session.add(v)
            await session.flush()
            session.add(CaseEvent(case_id=case.id, at=at(d(day), 17), actor_id=users[buyer].id,
                                  type="application.submitted",
                                  data={"version": 2, "amount": ev.decision_amount,
                                        "route": ev.approval_route}))  # fmt: skip
        app.submitted_version_id = v.id
        if s.outcome == "pending":
            app.status, app.step = "pending", 0
            continue
        for n, step in enumerate(route):
            day = add_business_days(day, 1 if n < 2 else 2)
            last = n == len(route) - 1
            session.add(ApprovalStep(application_id=app.id, version_id=v.id, step=n, tier=step["tier"],
                                     approver_id=step["approver_id"], result="approved", comment=None,
                                     targets=[], at=at(d(day), 10 + n)))  # fmt: skip
            session.add(CaseEvent(
                case_id=case.id, at=at(d(day), 10 + n), actor_id=step["approver_id"],
                type="approval.approved" if last else "approval.step_approved",
                data={"tier": step["tier"], "amount": ev.decision_amount, "quote": rec} if last
                else {"tier": step["tier"], "next": route[n + 1]["tier"]},
            ))  # fmt: skip
        await session.flush()
        app.snapshot = (await evaluation_out(session, case, d(day))).model_dump(mode="json")
    await session.flush()
    return len(SPECS)


def background_case(world: World, case_no: str | None) -> CaseFile | None:
    """背景案件の依頼の中身（仕入先シミュレータが、用意のない依頼にも見積を返すため）。基準日の世界の日付で。"""
    order = sorted(SPECS, key=lambda s: -s.days_ago)
    numbers = _case_numbers(order, {c.case_no for c in world.cases})
    hit = next(
        ((i, s) for i, (s, no) in enumerate(zip(order, numbers, strict=True)) if no == case_no),
        None,
    )
    if hit is None:
        return None
    i, s = hit
    requester = {u.department: u.login for u in world.company.users if u.role == "requester"}
    p = next(p for p in world.catalog.products if p.code == s.product)
    cat = next(c for c in world.catalog.categories if c.code == p.category)
    std = p.standard_unit_price or 10_000
    created = add_business_days(world.company.anchor - timedelta(days=s.days_ago), 0)
    return CaseFile.model_validate({
        "case_no": case_no, "title": s.title, "department": s.department, "requester": requester[s.department],
        "buyer": ("mizuno", "kitamura")[i % 2],
        "created_on": created, "status": "collecting",
        "request": {"product": p.code, "category": p.category, "quantity": s.quantity, "unit": p.unit,
                    "desired_date": add_business_days(created, 25),
                    "delivery_location": "本社" if s.department != "D-PC" else "静岡工場",
                    "budget_account": cat.budget_account, "budget_amount": round(std * s.quantity * 1.15, -3),
                    "estimated_unit_price": std, "requirements": [{"id": "req1", "text": REQUIREMENT[p.category]}],
                    "priorities": []},
        "quotes": [],
        "expected": {"judge_date": world.company.anchor, "quotes": {}, "case_findings": {}, "recommendation": {},
                     "tier": None},
    })  # fmt: skip
