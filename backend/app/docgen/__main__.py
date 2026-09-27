"""基準日の見積原本を domain/documents/ に書き出す。

uv run python -m app.docgen           # 書き出す
uv run python -m app.docgen --check   # 書き出さずに、リポジトリの原本と同じかを確かめる
"""

from __future__ import annotations

import argparse
import json
import sys

from app.docgen import GENERATOR_VERSION, render
from app.domain.loader import DEFAULT_DOMAIN_DIR, load_world

OUT = DEFAULT_DOMAIN_DIR / "documents"
# 画像を含む形式は、描画ライブラリの版や OS でバイト列が変わりうるので --check では比べない
RASTER = {"scan_jpg", "scan_pdf"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    world = load_world()
    manifest = []
    changed = []
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [(case, quote, "case") for case in world.cases for quote in case.quotes]
    jobs += [(world.case(f.case), f.quote, "anomaly") for f in world.fixtures]
    for case, quote, kind in jobs:
        r = render(world, case, quote)
        path = OUT / r.filename
        if args.check:
            if r.format not in RASTER and (not path.exists() or path.read_bytes() != r.content):
                changed.append(r.filename)
        else:
            path.write_bytes(r.content)
        manifest.append(
            {
                "kind": kind,
                "quote": r.quote_id,
                "case": r.case_no,
                "format": r.format,
                "file": r.filename,
                "media_type": r.media_type,
                "bytes": len(r.content),
                "sha256": r.sha256,
            }
        )

    body = (
        json.dumps(
            {"generator_version": GENERATOR_VERSION, "documents": manifest},
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    if args.check:
        if changed:
            print("原本が生成器の出力と違います:", ", ".join(changed), file=sys.stderr)
            return 1
        print(f"ok（{len(manifest)} 通）")
        return 0
    (OUT / "manifest.json").write_text(body, encoding="utf-8")
    print(f"{len(manifest)} 通を {OUT} に書き出しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
