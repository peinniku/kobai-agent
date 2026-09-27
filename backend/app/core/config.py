from __future__ import annotations

from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.loader import DEFAULT_DOMAIN_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="KOBAI_", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://kobai:kobai@localhost:54329/kobai"
    domain_dir: Path = DEFAULT_DOMAIN_DIR

    # デモ用アカウントの共通パスワード（本番デモでは環境変数で上書きする）
    demo_password: str = "kobai-demo"
    # ログイン画面にデモ用アカウントと共通パスワードを表示するか
    demo_login_hint: bool = True
    session_ttl_hours: int = 12

    # 「今日」を固定する（テストやデモの再現用）。未設定なら東京の今日。
    fixed_today: date | None = None

    cors_origins: list[str] = []
    log_json: bool = False


@cache
def get_settings() -> Settings:
    return Settings()
