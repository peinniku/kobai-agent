from __future__ import annotations

import hashlib
import secrets
from functools import cache

from pwdlib import PasswordHash


@cache
def _hasher() -> PasswordHash:
    return PasswordHash.recommended()


def hash_password(password: str) -> str:
    return _hasher().hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return _hasher().verify(password, hashed)


def new_token() -> str:
    """セッショントークン（URL セーフ、256 ビット）。"""
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    """DB に保存するのはトークンの SHA-256 だけ。漏れてもトークンは復元できない。"""
    return hashlib.sha256(token.encode()).hexdigest()
