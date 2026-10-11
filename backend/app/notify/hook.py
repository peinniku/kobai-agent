"""案件の出来事を書くと、同じトランザクションで通知の行も作る（呼び出し側は書き換えない）。

SQLAlchemy の before_flush で、新しく足された CaseEvent を見つけて Notification を足す。
シードのように通知の要らない書き込みは、セッションの info["notify"] = False で止める。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models import Case, CaseEvent, Notification
from app.notify.rules import CaseFacts, notes_for


def _before_flush(session: Session, _ctx: Any, _instances: Any) -> None:
    if session.info.get("notify") is False:
        return
    new_events = [o for o in session.new if isinstance(o, CaseEvent)]
    if not new_events:
        return
    with session.no_autoflush:
        for ev in new_events:
            case = session.get(Case, ev.case_id)
            if case is None:
                continue
            facts = CaseFacts(case.case_no, case.title, case.buyer_id, case.requester_id)
            for n in notes_for(ev.type, dict(ev.data or {}), ev.actor_id, facts):
                session.add(Notification(user_id=n.user_id, event=ev, case_id=case.id,
                                         kind=ev.type, text=n.text, tone=n.tone))  # fmt: skip


def install() -> None:
    if not event.contains(Session, "before_flush", _before_flush):
        event.listen(Session, "before_flush", _before_flush)
