"""出来事と通知を画面へ届ける（docs/m6_operations.md §3.1）。

PostgreSQL の LISTEN を 1 本だけ張り、届いた NOTIFY（case_event・notification の INSERT）を、
つながっている画面（タブごとの購読）へ配る。案件の出来事は、その案件を見られる人にだけ送る。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any

import asyncpg  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import Case, CaseEvent, Notification

log = logging.getLogger("kobai.broker")
CHANNEL = "kobai"


@dataclass(frozen=True)
class Viewer:
    user_id: int
    role: str
    department_code: str

    def can_see(self, department_code: str) -> bool:
        """依頼者は自部門の案件だけ（cases.router.visible_cases と同じ）。"""
        return self.role != "requester" or department_code == self.department_code


@dataclass(eq=False)
class Subscription:
    viewer: Viewer
    queue: asyncio.Queue[tuple[str, int, dict[str, Any]]] = field(
        default_factory=lambda: asyncio.Queue(maxsize=500)
    )


def event_payload(ev: CaseEvent, case: Case) -> dict[str, Any]:
    return {"id": ev.id, "case_no": case.case_no, "type": ev.type, "actor_id": ev.actor_id,
            "at": ev.at.isoformat() if ev.at else None}  # fmt: skip


def notification_payload(n: Notification, case: Case | None) -> dict[str, Any]:
    return {
        "id": n.id, "kind": n.kind, "text": n.text, "tone": n.tone,
        "case_no": case.case_no if case else None, "case_title": case.title if case else None,
        "created_at": n.created_at.isoformat() if n.created_at else None, "read": n.read_at is not None,
    }  # fmt: skip


class Broker:
    def __init__(self) -> None:
        self.subs: set[Subscription] = set()
        self._task: asyncio.Task[None] | None = None
        self.connected = False

    def subscribe(self, viewer: Viewer) -> Subscription:
        sub = Subscription(viewer)
        self.subs.add(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        self.subs.discard(sub)

    # ---- 配る ------------------------------------------------------------------------

    async def dispatch(self, msg: dict[str, Any]) -> None:
        """NOTIFY 1 件を、見られる購読へ配る。"""
        if not self.subs:
            return
        async with get_sessionmaker()() as db:
            if msg.get("kind") == "case":
                row = (
                    await db.execute(
                        select(CaseEvent, Case).join(Case, Case.id == CaseEvent.case_id)
                        .where(CaseEvent.id == int(msg["id"]))
                    )
                ).first()  # fmt: skip
                if row is None:
                    return
                ev, case = row
                payload = event_payload(ev, case)
                for s in list(self.subs):
                    if s.viewer.can_see(case.department_code):
                        self._put(s, ("case", ev.id, payload))
            elif msg.get("kind") == "notification":
                n = await db.get(Notification, int(msg["id"]))
                if n is None:
                    return
                case = await db.get(Case, n.case_id) if n.case_id else None
                payload = notification_payload(n, case)
                for s in list(self.subs):
                    if s.viewer.user_id == n.user_id:
                        self._put(s, ("notification", n.id, payload))

    def _put(self, s: Subscription, item: tuple[str, int, dict[str, Any]]) -> None:
        try:
            s.queue.put_nowait(item)
        except asyncio.QueueFull:
            log.warning("画面への配信が詰まっています（user %s）", s.viewer.user_id)

    # ---- LISTEN ----------------------------------------------------------------------

    async def run(self) -> None:
        """切れたらつなぎ直す。"""
        dsn = get_settings().database_url.replace("postgresql+asyncpg://", "postgresql://")
        while True:
            conn: Any = None
            try:
                conn = await asyncpg.connect(dsn)  # pyright: ignore[reportUnknownMemberType]
                inbox: asyncio.Queue[str] = asyncio.Queue()

                def on_notify(*args: Any, box: asyncio.Queue[str] = inbox) -> None:
                    box.put_nowait(args[-1])

                await conn.add_listener(CHANNEL, on_notify)
                self.connected = True
                log.info("LISTEN %s", CHANNEL)
                while not conn.is_closed():
                    try:
                        raw = await asyncio.wait_for(inbox.get(), timeout=30)
                    except TimeoutError:
                        await conn.execute("select 1")  # つながっているかの確認
                        continue
                    try:
                        await self.dispatch(json.loads(raw))
                    except Exception:
                        log.exception("出来事の配信に失敗 %s", raw)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("LISTEN が切れました。つなぎ直します")
            finally:
                self.connected = False
                if conn is not None:
                    with contextlib.suppress(Exception):
                        await conn.close()
            await asyncio.sleep(2)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None


broker = Broker()
