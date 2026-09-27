from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.core.config import get_settings
from app.models import AuthSession, User
from app.modules.auth import service
from app.modules.auth.deps import CurrentUser, Db, current_session

router = APIRouter(prefix="/api/auth", tags=["auth"])


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    name: str
    kana: str
    email: str
    role: str
    title: str
    tier: str | None
    department_code: str
    department_name: str

    @classmethod
    def of(cls, u: User) -> UserOut:
        return cls.model_validate(
            {**{k: getattr(u, k) for k in cls.model_fields if k != "department_name"},
             "department_name": u.department.name}
        )  # fmt: skip


class LoginIn(BaseModel):
    login: str
    password: str


class LoginOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut


class DemoAccount(BaseModel):
    login: str
    name: str
    role: str
    title: str


@router.post("/login", response_model=LoginOut)
async def login(
    body: LoginIn, db: Db, user_agent: Annotated[str | None, Header()] = None
) -> LoginOut:
    user = await service.authenticate(db, body.login.strip(), body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "ログイン ID またはパスワードが違います")
    issued = await service.issue_session(db, user, user_agent)
    return LoginOut(token=issued.token, expires_at=issued.session.expires_at, user=UserOut.of(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(db: Db, s: Annotated[AuthSession, Depends(current_session)]) -> None:
    await service.revoke(db, s)


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.of(user)


class DemoAccountsOut(BaseModel):
    """デモ用アカウント。公開デモでは共通パスワードも画面に出す（架空データのみのため）。"""

    password: str | None
    accounts: list[DemoAccount]


@router.get("/demo-accounts", response_model=DemoAccountsOut)
async def demo_accounts(db: Db) -> DemoAccountsOut:
    settings = get_settings()
    if not settings.demo_login_hint:
        return DemoAccountsOut(password=None, accounts=[])
    users = (await db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.id))).all()
    return DemoAccountsOut(
        password=settings.demo_password,
        accounts=[
            DemoAccount(login=u.login, name=u.name, role=u.role, title=u.title) for u in users
        ],
    )
