"""システム状態と定期の点検（docs/m6_operations.md §6）。

status() は管理者の画面に出す 1 枚：いま問題があるもの → 正常な項目。
check_once() は API の中で 5 分ごとに走り、回答期限切れ・読み取りの詰まり・LLM の上限額を見て、
出来事と通知を出す（同じものは 1 回だけ）。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core import clock
from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.llm.service import DbCallStore
from app.models import (
    AppMeta,
    Case,
    CaseEvent,
    CaseLock,
    CaseQuote,
    Inquiry,
    LlmCall,
    MailMessage,
    Notification,
    QuoteDocument,
    QuoteExtraction,
    Rfq,
    Supplier,
    User,
)

log = logging.getLogger("kobai.system")
Level = Literal["ok", "warn", "error"]
STUCK_MINUTES = 2
BUDGET_ALERT = 0.8
CHECK_SECONDS = 300


@dataclass
class Item:
    label: str
    value: str
    level: Level = "ok"
    case_no: str | None = None  # 押すと開く案件


@dataclass
class Section:
    key: str
    title: str
    items: list[Item] = field(default_factory=list)
    meter: tuple[float, float] | None = None  # （使った額, 上限）

    @property
    def level(self) -> Level:
        levels = [i.level for i in self.items]
        return "error" if "error" in levels else "warn" if "warn" in levels else "ok"


async def _reachable(url: str) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=2) as c:
            r = await c.get(url)
            return r.status_code < 500, round((time.perf_counter() - t0) * 1000)
    except httpx.HTTPError:
        return False, 0


def _start_of_today() -> datetime:
    t = datetime.now(clock.TOKYO)
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


async def status(db: AsyncSession, settings: Settings | None = None) -> list[Section]:
    s = settings or get_settings()
    out: list[Section] = []

    # サービス
    t0 = time.perf_counter()
    await db.execute(text("select 1"))
    db_ms = round((time.perf_counter() - t0) * 1000, 1)
    (mp_ok, mp_ms), (sim_ok, sim_ms) = await asyncio.gather(
        _reachable(f"{s.mailpit_url}/api/v1/info"), _reachable(f"{s.sim_url}/sim/api/health")
    )
    out.append(Section("services", "サービス", [
        Item("API", f"版 {__version__}・{s.env}"),
        Item("データベース", f"応答 {db_ms} ms", "warn" if db_ms > 200 else "ok"),
        Item("メールサーバ（Mailpit）", f"応答 {mp_ms} ms" if mp_ok else "つながりません", "ok" if mp_ok else "error"),
        Item("仕入先シミュレータ", f"応答 {sim_ms} ms" if sim_ok else "つながりません（デモの返信が止まります）",
             "ok" if sim_ok else "warn"),
    ]))  # fmt: skip

    # LLM
    today = _start_of_today()
    spent = await DbCallStore(db).spent_today_jpy()
    calls = (await db.scalars(select(LlmCall).where(LlmCall.created_at >= today))).all()
    lat = [c.latency_ms for c in calls]
    failed = await db.scalar(
        select(func.count()).select_from(QuoteExtraction).where(
            QuoteExtraction.created_at >= today, QuoteExtraction.source == "manual",
            QuoteExtraction.error.is_not(None),
        )
    )  # fmt: skip
    ratio = spent / s.llm_daily_budget_jpy if s.llm_daily_budget_jpy else 0
    out.append(Section("llm", "AI（LLM）", [
        Item("提供元", s.llm_provider),
        Item("見積の読み取り", f"{s.llm_model_extract}（読めなければ {s.llm_model_extract_escalate}）"),
        Item("申請書の起草", s.llm_model_draft),
        Item("今日の費用", f"{spent:.2f} 円 / 上限 {s.llm_daily_budget_jpy:.0f} 円",
             "error" if ratio >= 1 else "warn" if ratio >= BUDGET_ALERT else "ok"),
        Item("今日の呼び出し", f"{len(calls)} 回" + (f"・所要時間の中央値 {statistics.median(lat) / 1000:.1f} 秒" if lat else "")),
        Item("今日の読み取りの失敗", f"{failed or 0} 件", "warn" if failed else "ok"),
    ], meter=(spent, s.llm_daily_budget_jpy)))  # fmt: skip

    # 取り込み
    stuck_since = clock.now() - timedelta(minutes=STUCK_MINUTES)
    stuck = (
        await db.execute(
            select(CaseQuote, Case).join(Case, Case.id == CaseQuote.case_id)
            .where(CaseQuote.status == "reading", CaseQuote.received_at < stuck_since)
        )
    ).all()  # fmt: skip
    review = await db.scalar(
        select(func.count()).select_from(CaseQuote).where(CaseQuote.status == "review")
    )
    ingest = Section("ingest", "見積の取り込み", [
        Item(f"読み取り中のまま {STUCK_MINUTES} 分を超えた見積", f"{q.key}", "warn", c.case_no) for q, c in stuck
    ])  # fmt: skip
    if not stuck:
        ingest.items.append(Item(f"読み取り中のまま {STUCK_MINUTES} 分を超えた見積", "なし"))
    ingest.items.append(Item("確認待ちの見積", f"{review or 0} 件"))
    out.append(ingest)

    # メール
    unrouted = await db.scalar(
        select(func.count()).select_from(MailMessage).where(MailMessage.status == "unrouted")
    )
    last_in = await db.scalar(
        select(func.max(MailMessage.created_at)).where(MailMessage.direction == "in")
    )
    late = (
        await db.execute(
            select(Rfq, Case).join(Case, Case.id == Rfq.case_id)
            .where(Rfq.answered_at.is_(None), Rfq.declined.is_(False), Rfq.due_on < clock.today())
        )
    ).all()  # fmt: skip
    waiting_inq = await db.scalar(
        select(func.count()).select_from(Inquiry).where(Inquiry.status == "sent")
    )
    mail = Section("mail", "メール", [
        Item("振り分け待ち", f"{unrouted or 0} 通", "warn" if unrouted else "ok"),
        Item("最後に受信した時刻", last_in.astimezone(clock.TOKYO).strftime("%-m/%-d %H:%M") if last_in else "まだ受信していません"),
        Item("回答待ちの照会", f"{waiting_inq or 0} 件"),
    ])  # fmt: skip
    names = {x.code: x.name for x in (await db.scalars(select(Supplier))).all()}
    for r, c in late:
        mail.items.append(Item("回答期限を過ぎた見積依頼",
                               f"{names.get(r.supplier_code, r.supplier_code)}（期限 {r.due_on:%-m/%-d}）", "warn", c.case_no))  # fmt: skip
    out.append(mail)

    # ロック
    locks = (
        await db.execute(
            select(CaseLock, Case, User).join(Case, Case.id == CaseLock.case_id)
            .join(User, User.id == CaseLock.user_id)
        )
    ).all()  # fmt: skip
    lock_sec = Section("locks", "申請書の占有", [
        Item(f"{u.name}が編集中", f"{c.case_no}・{lk.expires_at.astimezone(clock.TOKYO):%H:%M} まで", "ok", c.case_no)
        for lk, c, u in locks
    ])  # fmt: skip
    if not locks:
        lock_sec.items.append(Item("編集中の申請書", "なし"))
    out.append(lock_sec)

    # デモ
    meta = await db.get(AppMeta, "demo")
    v: dict[str, Any] = meta.value if meta else {}
    out.append(Section("demo", "デモのデータ", [
        Item("基準日", str(v.get("anchor", "—"))),
        Item("デモの日付へのずらし", f"{v.get('shift_days', 0)} 日"),
        Item("シードした日時", _jst(v.get("seeded_at"))),
    ]))  # fmt: skip
    return out


# ---- 定期の点検 -------------------------------------------------------------------------


async def check_once(db: AsyncSession, settings: Settings | None = None) -> dict[str, int]:
    """回答期限切れ → 出来事（担当に通知）、読み取りの詰まり・上限額 → 管理者に通知。同じものは 1 回だけ。"""
    s = settings or get_settings()
    done = {"overdue": 0, "stuck": 0, "budget": 0}
    names = {x.code: x.name for x in (await db.scalars(select(Supplier))).all()}

    for r in (
        await db.scalars(
            select(Rfq).where(Rfq.answered_at.is_(None), Rfq.declined.is_(False),
                              Rfq.due_on < clock.today(), Rfq.overdue_at.is_(None))
        )
    ).all():  # fmt: skip
        r.overdue_at = clock.now()
        db.add(CaseEvent(case_id=r.case_id, actor_id=None, type="rfq.overdue",
                         data={"supplier": r.supplier_code, "supplier_name": names.get(r.supplier_code, ""),
                               "due": f"{r.due_on:%-m/%-d}"}))  # fmt: skip
        done["overdue"] += 1

    admins = (await db.scalars(select(User.id).where(User.role == "admin"))).all()
    stuck_since = clock.now() - timedelta(minutes=STUCK_MINUTES)
    for q, c in (
        await db.execute(
            select(CaseQuote, Case).join(Case, Case.id == CaseQuote.case_id)
            .join(QuoteDocument, QuoteDocument.id == CaseQuote.document_id)
            .where(CaseQuote.status == "reading", CaseQuote.received_at < stuck_since)
        )
    ).all():  # fmt: skip
        text_ = f"見積 {q.key} の読み取りが止まっています。管理者の操作で読み直せます"
        seen = await db.scalar(
            select(Notification.id).where(Notification.kind == "quote.stuck", Notification.case_id == c.id,
                                          Notification.text == text_)
        )  # fmt: skip
        if seen is None:
            for a in admins:
                db.add(
                    Notification(
                        user_id=a, case_id=c.id, kind="quote.stuck", tone="warn", text=text_
                    )
                )
            done["stuck"] += 1

    spent = await DbCallStore(db).spent_today_jpy()
    if s.llm_daily_budget_jpy and spent >= s.llm_daily_budget_jpy * BUDGET_ALERT:
        seen = await db.scalar(
            select(Notification.id).where(Notification.kind == "llm.budget",
                                          Notification.created_at >= _start_of_today())
        )  # fmt: skip
        if seen is None:
            for a in admins:
                db.add(Notification(user_id=a, kind="llm.budget", tone="warn",
                                    text=f"今日の AI の費用が上限の {round(spent / s.llm_daily_budget_jpy * 100)}% に達しました"
                                         f"（{spent:.0f} / {s.llm_daily_budget_jpy:.0f} 円）"))  # fmt: skip
            done["budget"] = 1
    await db.flush()
    return done


async def watch() -> None:
    while True:
        await asyncio.sleep(CHECK_SECONDS)
        try:
            async with get_sessionmaker()() as db:
                got = await check_once(db)
                await db.commit()
                if any(got.values()):
                    log.info("定期の点検 %s", got)
        except Exception:
            log.exception("定期の点検に失敗")


_task: asyncio.Task[None] | None = None


def start() -> None:
    global _task
    if _task is None:
        _task = asyncio.create_task(watch())


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _task
        _task = None


def _jst(iso: object) -> str:
    """保存した時刻（UTC）を日本時間で。"""
    if not isinstance(iso, str):
        return "—"
    from datetime import datetime

    return datetime.fromisoformat(iso).astimezone(clock.TOKYO).strftime("%Y-%m-%d %H:%M")

