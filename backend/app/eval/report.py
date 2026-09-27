"""抽出の評価の結果（docs/eval/runs/*.json）から、比較の表（docs/eval/m3-extraction.md）を作る。

uv run python -m app.eval.report
"""

from __future__ import annotations

import json
from typing import Any

from app.eval.extraction import RUNS, summarize

OUT = RUNS.parent / "m3-extraction.md"
ORDER = ["oracle", "lite-only", "flash-only", "pipeline"]
TITLE = {
    "oracle": "理想の読み取り手（基準線）",
    "lite-only": "Flash-Lite だけ",
    "flash-only": "Flash だけ",
    "pipeline": "既定の流れ（Flash-Lite → 問題があれば Flash）",
}


def _load() -> dict[str, dict[str, Any]]:
    runs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in RUNS.glob("*.json")}
    return dict(sorted(runs.items(), key=lambda kv: ORDER.index(kv[0]) if kv[0] in ORDER else 99))


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def render(runs: dict[str, dict[str, Any]]) -> str:
    out = [
        "# M3 抽出の評価",
        "",
        "> `uv run python -m app.eval.extraction` の結果から `uv run python -m app.eval.report` で作る。手で直さない。",
        "> 原本は `domain/documents/`（基準案件 14 通・異常系 10 通）、正解は `domain/cases/`・`domain/extraction/` の YAML。",
        "",
        "## まとめ",
        "",
        "| 読み方 | 項目の正答率 | 主要項目がすべて正しい原本 | 誤りを「要確認」で止めた | 黙った誤り | 期待した「要確認」 | 判定・推薦まで正しい案件 | 上位モデルへ | 1 通の平均時間 | 費用（24 通・有料枠の単価で推定） |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, run in runs.items():
        s = summarize(run)
        cost = "—" if name == "oracle" else f"約 {s['cost_total_jpy']:.1f} 円"
        latency = "—" if name == "oracle" else f"{s['latency_avg_s']:.1f} 秒"
        out.append(
            f"| {TITLE.get(name, name)} | {_pct(s['field_accuracy'])} | {s['key_all_correct']}/{s['documents']} "
            f"| {s['wrong_but_flagged']} | {s['silent_errors']} | {s['review_ok']}/{s['review_expected']} "
            f"| {s['cases_ok']}/{s['cases']} | {s['escalated']} | {latency} | {cost} |"
        )
    out += [
        "",
        "- **主要項目**：仕入先・有効期限・明細（数量・単価・金額）・小計・値引き・送料・納期・最小発注数量・必須条件。総調達コストと判定に効くもの。",
        "- **黙った誤り**：主要項目を間違えたのに「要確認」が 1 つも出なかった原本。ここが 0 であることが一番大事（人が気づけない誤り）。",
        "- **判定・推薦まで正しい案件**：抽出した見積をそのまま判定エンジンに入れて、総調達コスト・判定・推薦が正解と一致した基準案件。",
        "- 費用は有料枠の単価（`backend/app/llm/pricing.yaml`、公式の価格表で 2026-09-28 に確認）での推定。無料枠で動かした場合の実費は 0 円。",
        "",
    ]
    for name, run in runs.items():
        if name == "oracle":
            continue
        out += [
            f"## {TITLE.get(name, name)}",
            "",
            f"モデル：`{run['label']}`・指示文 {run['prompt_version']}・{run['ran_at']}",
            "",
        ]
        out += ["| 原本 | 形式 | 項目 | 時間 | 結果 |", "|---|---|---|---|---|"]
        for d in run["documents"]:
            if d["key_all_correct"] and not d["wrong"]:
                verdict = "正しい"
            elif d["key_all_correct"]:
                verdict = f"主要項目は正しい（{', '.join(d['wrong'])}）"
            elif d["wrong_but_flagged"]:
                verdict = f"誤り・要確認で停止（{', '.join(d['wrong'])}）"
            else:
                verdict = f"**誤り**（{', '.join(d['wrong'])}）"
            if d.get("escalated"):
                verdict += "・上位モデルで読み直し"
            if d.get("error"):
                verdict = f"失敗：{d['error']}"
            out.append(
                f"| {d['quote']} | {d['format']} | {d['correct']}/{d['fields']} | {d['latency_ms'] / 1000:.1f} 秒 | {verdict} |"
            )
        bad = [c for c in run["cases"] if not c["ok"]]
        out += ["", "判定・推薦：" + ("すべて正解と一致" if not bad else "")]
        for c in bad:
            out.append(f"- {c['case']}：{'；'.join(c.get('wrong', [])) or c.get('reason', '')}")
        out.append("")
    return "\n".join(out) + "\n"


def main() -> None:
    OUT.write_text(render(_load()), encoding="utf-8")
    print(f"{OUT} を書きました")


if __name__ == "__main__":
    main()
