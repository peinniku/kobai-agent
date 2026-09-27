from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select

from app.core import clock
from app.models import AuthSession, User
from app.modules.auth.deps import AdminUser, Db

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminUserOut(BaseModel):
    id: int
    login: str
    name: str
    email: str
    role: str
    title: str
    tier: str | None
    department_name: str
    is_active: bool
    last_seen_at: datetime | None
    active_sessions: int


@router.get("/users", response_model=list[AdminUserOut])
async def users(db: Db, _: AdminUser) -> list[AdminUserOut]:
    now = clock.now()
    live = AuthSession.revoked_at.is_(None) & (AuthSession.expires_at > now)
    stats = (
        select(
            AuthSession.user_id,
            func.max(AuthSession.last_seen_at).label("last_seen_at"),
            func.count().filter(live).label("active"),
        )
        .group_by(AuthSession.user_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(User, stats.c.last_seen_at, stats.c.active)
            .outerjoin(stats, stats.c.user_id == User.id)
            .order_by(User.id)
        )
    ).all()
    return [
        AdminUserOut(
            id=u.id, login=u.login, name=u.name, email=u.email, role=u.role, title=u.title,
            tier=u.tier, department_name=u.department.name, is_active=u.is_active,
            last_seen_at=seen, active_sessions=active or 0,
        )
        for u, seen, active in rows
    ]  # fmt: skip
