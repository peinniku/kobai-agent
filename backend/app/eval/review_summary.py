"""盲評価の採点（評価者ごとの JSON）を、鍵で版に戻して集計する。

    uv run python -m app.eval.review_summary --key <鍵> 採点.json [採点.json:swapped ...]

「:swapped」を付けた採点は、A と B を入れ替えた材料で付けたもの（位置の偏りを見るため）。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def unblind(scores: dict[str, Any], key: dict[str, Any], swapped: bool) -> list[dict[str, Any]]:
    out = []
    for p in scores["pairs"]:
        k = key[p["id"]]
        a, b = (k["B"], k["A"]) if swapped else (k["A"], k["B"])
        prefer = {"A": a, "B": b}.get(p["prefer"], "same")
        out.append({"id": p["id"], "case": k["case"], "scenario": k["scenario"],
                    a: p["A"], b: p["B"], "prefer": prefer, "why": p.get("why", "")})  # fmt: skip
    return out


def summarize(rows: list[dict[str, Any]], versions: list[str]) -> dict[str, Any]:
    res: dict[str, Any] = {}
    for v in versions:
        scores = [r[v]["score"] for r in rows]
        flags = Counter(f for r in rows for f in r[v].get("flags", []))
        res[v] = {
            "mean": sum(scores) / len(scores),
            "ge4": sum(s >= 4 for s in scores),
            "flags": dict(flags),
        }
    res["prefer"] = dict(Counter(r["prefer"] for r in rows))
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True)
    ap.add_argument("files", nargs="+")
    args = ap.parse_args()
    key = json.loads(Path(args.key).read_text(encoding="utf-8"))
    versions = sorted({v for k in key.values() for v in (k["A"], k["B"])})
    all_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for spec in args.files:
        path, _, flag = spec.partition(":")
        scores = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = unblind(scores, key, flag == "swapped")
        name = scores.get("reviewer", Path(path).stem)
        all_rows[name] = rows
        print(f"== {name}", json.dumps(summarize(rows, versions), ensure_ascii=False))
    merged = [r for rows in all_rows.values() for r in rows]
    print("== 全員", json.dumps(summarize(merged, versions), ensure_ascii=False))


if __name__ == "__main__":
    main()
