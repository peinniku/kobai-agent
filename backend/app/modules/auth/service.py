from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import get_settings
from app.core.security import new_token, token_digest, verify_password
from app.models import AuthSession, User

# last_seen_at の更新はこの間隔より細かくしない（毎リクエストの書き込みを避ける）
TOUCH_INTERVAL = timedelta(seconds=60)


@dataclass(frozen=True)
class IssuedSession:
    token: str
    session: AuthSession


async def authenticate(db: AsyncSession, login: str, password: str) -> User | None:
    user = await db.scalar(select(User).where(User.login == login, User.is_active.is_(True)))
    if user is None or not verify_password(password, user.password_hash):
        return None
    return user


async def issue_session(db: AsyncSession, user: User, user_agent: str | None) -> IssuedSession:
    token = new_token()
    ttl = timedelta(hours=get_settings().session_ttl_hours)
    s = AuthSession(
        user_id=user.id,
        token_hash=token_digest(token),
        expires_at=clock.now() + ttl,
        user_agent=(user_agent or "")[:255] or None,
    )
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return IssuedSession(token=token, session=s)


async def resolve(db: AsyncSession, token: str) -> AuthSession | None:
    now = clock.now()
    s = await db.scalar(select(AuthSession).where(AuthSession.token_hash == token_digest(token)))
    if s is None or s.revoked_at is not None or s.expires_at <= now or not s.user.is_active:
        return None
    if now - s.last_seen_at > TOUCH_INTERVAL:
        await db.execute(update(AuthSession).where(AuthSession.id == s.id).values(last_seen_at=now))
        await db.commit()
    return s


async def revoke(db: AsyncSession, session: AuthSession, at: datetime | None = None) -> None:
    await db.execute(
        update(AuthSession).where(AuthSession.id == session.id).values(revoked_at=at or clock.now())
    )
    await db.commit()
