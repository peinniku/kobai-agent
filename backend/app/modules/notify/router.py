"""画面への通知と自動更新（docs/m6_operations.md §3）。

- GET  /api/stream               SSE：案件の出来事（event: case）と自分あての通知（event: notification）
- GET  /api/notifications        自分あての通知（新しい順）と未読の数
- POST /api/notifications/read   既読にする（ids を省くとすべて）
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, update

from app.core.clock import now
from app.core.db import get_sessionmaker
from app.models import Case, CaseEvent, Notification
from app.modules.auth.deps import CurrentUser, Db
from app.notify.broker import Viewer, broker, event_payload

router = APIRouter(prefix="/api", tags=["notify"])

PING_SECONDS = 20
REPLAY_LIMIT = 200


class NotificationOut(BaseModel):
    id: int
    kind: str
    text: str
    tone: str
    case_no: str | None
    case_title: str | None
    created_at: datetime
    read: bool


class NotificationsOut(BaseModel):
    items: list[NotificationOut]
    unread: int


class ReadIn(BaseModel):
    ids: list[int] | None = None


def _sse(kind: str, id_: int | None, data: dict[str, Any]) -> str:
    head = f"id: {id_}\n" if id_ is not None and kind == "case" else ""
    return f"{head}event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _replay(viewer: Viewer, after: int) -> list[str]:
    """再接続のとき、取りこぼした出来事を送り直す（見られる案件のものだけ、最大 200 件）。"""
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(CaseEvent, Case).join(Case, Case.id == CaseEvent.case_id)
                .where(CaseEvent.id > after).order_by(CaseEvent.id).limit(REPLAY_LIMIT)
            )
        ).all()  # fmt: skip
    return [
        _sse("case", ev.id, event_payload(ev, c))
        for ev, c in rows
        if viewer.can_see(c.department_code)
    ]


@router.get("/stream")
async def stream(
    request: Request, user: CurrentUser, db: Db, last_event_id: str | None = Header(default=None)
) -> StreamingResponse:
    viewer = Viewer(user.id, user.role, user.department_code)
    # 認証に使ったセッションをここで返す。開いたままだと、つながっている間ずっと
    # トランザクションと接続を握り続ける（TRUNCATE やマイグレーションが止まる）
    await db.close()

    async def gen() -> AsyncIterator[str]:
        sub = broker.subscribe(viewer)
        try:
            yield f"retry: 3000\nevent: hello\ndata: {json.dumps({'live': broker.connected})}\n\n"
            if last_event_id and last_event_id.isdigit():
                for chunk in await _replay(viewer, int(last_event_id)):
                    yield chunk
            while not await request.is_disconnected():
                try:
                    kind, id_, data = await asyncio.wait_for(sub.queue.get(), timeout=PING_SECONDS)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield _sse(kind, id_, data)
        finally:
            broker.unsubscribe(sub)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/notifications", response_model=NotificationsOut)
async def notifications(db: Db, user: CurrentUser) -> NotificationsOut:
    rows = (
        await db.execute(
            select(Notification, Case).outerjoin(Case, Case.id == Notification.case_id)
            .where(Notification.user_id == user.id)
            .order_by(Notification.created_at.desc(), Notification.id.desc()).limit(50)
        )
    ).all()  # fmt: skip
    unread = await db.scalar(
        select(func.count()).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    )
    return NotificationsOut(
        items=[
            NotificationOut(
                id=n.id,
                kind=n.kind,
                text=n.text,
                tone=n.tone,
                case_no=c.case_no if c else None,
                case_title=c.title if c else None,
                created_at=n.created_at,
                read=n.read_at is not None,
            )
            for n, c in rows
        ],
        unread=unread or 0,
    )


@router.post("/notifications/read", response_model=NotificationsOut)
async def mark_read(body: ReadIn, db: Db, user: CurrentUser) -> NotificationsOut:
    stmt = update(Notification).where(
        Notification.user_id == user.id, Notification.read_at.is_(None)
    )
    if body.ids is not None:
        stmt = stmt.where(Notification.id.in_(body.ids))
    await db.execute(stmt.values(read_at=now()))
    await db.commit()
    return await notifications(db, user)
