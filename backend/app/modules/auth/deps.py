"""認証・認可の依存関係。

トークンは `Authorization: Bearer <token>` で受け取る。ブラウザ側はタブごとに
sessionStorage へ保存するので、タブごとに別のアカウントでログインできる
（購買担当と決裁者を並べてデモするため）。
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.models import AuthSession, Role, User
from app.modules.auth import service

_bearer = HTTPBearer(auto_error=False)

Db = Annotated[AsyncSession, Depends(get_db)]


async def current_session(
    db: Db,
    cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthSession:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "ログインが必要です")
    s = await service.resolve(db, cred.credentials)
    if s is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "セッションが無効です。ログインし直してください"
        )
    return s


async def current_user(s: Annotated[AuthSession, Depends(current_session)]) -> User:
    return s.user


CurrentUser = Annotated[User, Depends(current_user)]


def require_roles(*roles: Role) -> Callable[..., Coroutine[Any, Any, User]]:
    allowed = {r.value for r in roles}

    async def dep(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません")
        return user

    return dep


AdminUser = Annotated[User, Depends(require_roles(Role.admin))]
