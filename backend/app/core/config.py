from __future__ import annotations

from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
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

    # ---- LLM（docs/m3_ingest.md §6） ----
    # auto：キーがあれば実際の API（モデル名で Gemini / Claude を選ぶ）、なければ記録済みの応答だけ。
    # replay：キーがあっても API を呼ばない（公開デモ・CI）
    llm_provider: Literal["auto", "gemini", "anthropic", "replay", "fake"] = "auto"
    # 結果を再現できるよう、別名（-latest）ではなく版を決めて使う（M3-7 の評価で決めた）
    llm_model_extract: str = "gemini-3.5-flash-lite"
    llm_model_extract_escalate: str = "gemini-3.8-flash"
    llm_model_anthropic: str = "claude-haiku-4-5-20251001"
    # 申請書の起草・修正（M4）
    llm_model_draft: str = "gemini-3.5-flash-lite"
    # 記録・キャッシュの文章を流す速さ（字/秒）。実際のモデルが書く速さに近づける。0 なら待たない
    replay_stream_cps: float = 260
    # キーは標準の名前（GEMINI_API_KEY など）でも KOBAI_ 付きでも読む。ログや画面には出さない
    gemini_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("KOBAI_GEMINI_API_KEY", "GEMINI_API_KEY")
    )
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("KOBAI_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
    )
    deepseek_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "KOBAI_DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY", "DEEP_SEEK_API_KEY"
        ),
    )

    @field_validator("gemini_api_key", "anthropic_api_key", "deepseek_api_key", mode="before")
    @classmethod
    def _blank_is_none(cls, v: object) -> object:
        """空のキー（.env の「GEMINI_API_KEY=」）は、キーなしとして扱う（空で API を呼ばない）。"""
        if isinstance(v, str) and not v.strip():
            return None
        if isinstance(v, SecretStr) and not v.get_secret_value().strip():
            return None
        return v

    # メール（docs/m5_mail.md）：送信は Mailpit の SMTP、受信は Mailpit の API から。外には出さない
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    mailpit_url: str = "http://localhost:8025"
    # Mailpit からの新着の知らせ（Webhook）に付ける合言葉。空なら確かめない（開発用）
    mail_webhook_token: str = ""
    # 会社のメールの領域。送信元は担当者のアドレス、ここにない差出人のメールだけを受信として扱う
    mail_domain: str = "asanagi-seimitsu.example.jp"
    # 仕入先シミュレータ（docs/m5_mail.md §6）：デモの日付を API から聞き、返信の前に待つ秒数
    api_url: str = "http://localhost:8000"
    sim_url: str = "http://localhost:8100"
    sim_delay_seconds: int = 10
    sim_state_path: Path = Path("var/simulator/state.json")
    # 1 日（東京）の実 API 呼び出しの上限額（推定、円）。超えたら記録済みの応答だけで動く
    llm_daily_budget_jpy: float = 100.0
    llm_timeout_s: float = 120.0
    # 費用の推定に使う為替（円／ドル）
    usd_jpy: float = 150.0

    # 見積の原本を置く場所
    storage_dir: Path = Path(__file__).resolve().parents[2] / "var" / "storage"

    @property
    def replay_dir(self) -> Path:
        return self.domain_dir / "replays"


@cache
def get_settings() -> Settings:
    return Settings()
