"""原本のファイルの置き場所。内容のハッシュで名前を付けるので、同じファイルは 1 つだけ置く。"""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.core.config import get_settings


def _root() -> Path:
    return get_settings().storage_dir


def save(data: bytes, filename: str) -> tuple[str, str]:
    """(保存先の相対パス, SHA-256)。"""
    sha = hashlib.sha256(data).hexdigest()
    ext = Path(filename).suffix.lower()[:8]
    rel = f"{sha[:2]}/{sha}{ext}"
    path = _root() / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return rel, sha


def load(rel: str) -> bytes:
    root = _root().resolve()
    path = (root / rel).resolve()
    if root not in path.parents:
        raise ValueError("保存先の外は読めません")
    return path.read_bytes()
