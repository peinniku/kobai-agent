"""OpenAPI 仕様を JSON で書き出す（フロントエンドの型生成用）。

uv run python -m app.openapi_dump > ../frontend/openapi.json
"""

import json
import sys

from app.main import create_app

json.dump(create_app().openapi(), sys.stdout, ensure_ascii=False, indent=2)
sys.stdout.write("\n")
