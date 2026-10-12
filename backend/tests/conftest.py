from __future__ import annotations

import os
import tempfile

# 設定はキャッシュされるので、app を import する前に決める
os.environ.setdefault(
    "KOBAI_DATABASE_URL", "postgresql+asyncpg://kobai:kobai@localhost:54329/kobai_test"
)
os.environ["KOBAI_ENV"] = "test"
os.environ["KOBAI_FIXED_TODAY"] = "2026-10-01"  # 基準日＝今日（平行移動なし）
os.environ["KOBAI_DEMO_PASSWORD"] = "test-pass"
# 見積の原本はテストごとの一時ディレクトリに置く。LLM は記録済みの応答だけを使う
os.environ["KOBAI_STORAGE_DIR"] = tempfile.mkdtemp(prefix="kobai-storage-")
os.environ["KOBAI_LLM_PROVIDER"] = "replay"
os.environ["KOBAI_REPLAY_STREAM_CPS"] = "0"  # 記録の文章を待たずに流す
