"""モデル比較の報告（docs/m7_evaluation.md §4）→ docs/eval/m7-models.md。

決め方は前もって固定：黙った誤り（読み取り）・事実にない記述のすり抜け（起草）が 0 のモデルの中で、
主な指標が最良から 1 ポイント以内なら安い方。費用も同じくらいなら速い方。

  uv run python -m app.eval.models_report
"""

from __future__ import annotations

import json
from pathlib import Path
from statistics import mean
from typing import Any

from app.eval import drafting, extraction

RUNS = extraction.RUNS
OUT = RUNS.parents[1] / "eval" / "m7-models.md"

# 読み取り（生成 100 通）：モデル → 回の結果ファイル
GENERATED = {
    "Gemini Flash-Lite（既定：怪しければ Flash）": ["gen-default", "gen-lite-2"],
    "Gemini Flash": ["gen-flash-1", "gen-flash-2"],
    "DeepSeek Flash": ["gen-deepseek-1", "gen-deepseek-2"],
}
BASE = {
    "Gemini Flash-Lite（既定：怪しければ Flash）": "gemini-3.5-flash-lite_plus_gemini-3.8-flash",
    "Gemini Flash": "gemini-flash",
    "DeepSeek Flash": "deepseek-flash",
}
DRAFTING = {"Gemini Flash-Lite": "lite", "Gemini Flash": "flash", "DeepSeek Flash": "deepseek"}
INQUIRY = {"Gemini Flash-Lite": "gemini-3.5-flash-lite", "Gemini Flash": "gemini-3.8-flash",
           "DeepSeek Flash": "deepseek-flash"}  # fmt: skip


# 表から決まらないこと（人が書く。数字は上の表から）
NOTES = [
    "- **見積の読み取り**：決め方に従うと DeepSeek Flash（正答は同じで、1 通あたり約 0.16 円安い）。"
    "ただし既定を変えるには、デモ・CI・過去事例の記録（`domain/replays/`）をすべて DeepSeek で録り直す必要があり、"
    "見積の原本を中国のサービスに送ることにもなる。年 4,000 通として差は年 約 640 円。"
    "**設定はまだ変えていない**（Flash-Lite のまま）。変えるかは判断待ち。",
    "- Gemini Flash は 24 通のうち X-06（26 行の明細）で応答が JSON にならず人の入力へ回り、"
    "X-08 で保証の条件を読み違えた（同じ原本の外貨の「要確認」は出たが、読み違えた項目には出なかったので黙った誤りに数える）。"
    "遅く高いこともあり、どの用途でも既定にしない。怪しい値の読み直し先としては残す（どの回でも読み直しは 0 回だった）。",
    "- **照会の回答**：3 モデルとも 12/12。時間と費用はこの評価では記録していないので、同点として今の既定（Flash-Lite）のまま。",
]


def _json(p: Path) -> dict[str, Any] | None:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _pick(rows: list[dict[str, Any]], score: str, safe: str) -> str | None:
    """安全（safe が 0）なものの中で、score が最良から 1 ポイント以内なら安い方、同じくらいなら速い方。"""
    ok = [r for r in rows if r[safe] == 0]
    if not ok:
        return None
    best = max(r[score] for r in ok)
    near = [r for r in ok if best - r[score] <= 1.0]
    return min(near, key=lambda r: (round(r["cost"], 1), r["latency"]))["name"]


def extraction_rows() -> list[dict[str, Any]]:
    rows = []
    for name, files in GENERATED.items():
        runs = [r for f in files if (r := _json(RUNS / "generated" / f"{f}.json"))]
        if not runs:
            continue
        ss = [extraction.summarize(r) for r in runs]
        base = _json(RUNS / f"{BASE[name]}.json")
        b = extraction.summarize(base) if base else None
        rows.append({
            "name": name, "runs": len(ss),
            "key": [s["key_all_correct"] for s in ss], "docs": ss[0]["documents"],
            "cases": [f"{s['cases_ok']}/{s['cases']}" for s in ss],
            "silent": sum(s["silent_errors"] for s in ss) + (b["silent_errors"] if b else 0),
            "base": f"{b['key_all_correct']}/{b['documents']}・黙った誤り {b['silent_errors']}" if b else "—",
            "score": mean(s["key_all_correct"] / s["documents"] * 100 for s in ss),
            "latency": mean(s["latency_avg_s"] for s in ss),
            "cost": mean(s["cost_total_jpy"] / s["documents"] for s in ss),
        })  # fmt: skip
    return rows


def drafting_rows() -> list[dict[str, Any]]:
    rows = []
    for name, f in DRAFTING.items():
        run = _json(drafting.RUNS / f"{f}.json")
        if not run:
            continue
        s = drafting.summarize(run)
        rows.append({
            "name": name, "first": f"{s['first_ok']}/{s['drafts']}", "final": f"{s['final_ok']}/{s['drafts']}",
            "human": s["stopped_for_human_reason"], "other": s["other_failures"],
            "followed": f"{s['followed']}/{s['revisions']}", "scope": f"{s['in_scope']}/{s['revisions']}",
            "score": (s["followed"] + s["in_scope"]) / max(1, 2 * s["revisions"]) * 100,
            "safe": s["other_failures"], "latency": s["latency_avg_s"],
            "cost": s["cost_total_jpy"],
        })  # fmt: skip
    return rows


def inquiry_rows() -> list[dict[str, Any]]:
    rows = []
    for name, f in INQUIRY.items():
        run = _json(RUNS / "inquiry" / f"{f}.json")
        if not run:
            continue
        # 読めないはずの値を補った・違う値を補った（黙った誤りにあたる）。読まずに人へ回したのは数えない
        wrong_value = sum(
            1
            for r in run["rows"]
            for k, v in r["got"].items()
            if v is not None and v != r["expected"].get(k)
        )
        rows.append({"name": name, "passed": f"{run['passed']}/{run['total']}",
                     "score": run["passed"] / run["total"] * 100, "safe": wrong_value,
                     "latency": 0.0, "cost": 0.0})  # fmt: skip
    return rows


def render() -> str:
    ex, dr, iq = extraction_rows(), drafting_rows(), inquiry_rows()
    for r in ex:
        r["safe"] = r["silent"]
    pick_ex = _pick(ex, "score", "safe")
    pick_dr = _pick(dr, "score", "safe")
    pick_iq = _pick(iq, "score", "safe")
    out = [
        "# M7 モデル比較",
        "",
        "> `uv run python -m app.eval.models_report` で作る。手で直さない。決め方は前もって固定（docs/m7_evaluation.md §4）：",
        "> 黙った誤りが 0 のモデルの中で、主な指標が最良から 1 ポイント以内なら安い方、費用も同じくらいなら速い方。",
        "",
        "## 見積の読み取り",
        "",
        "生成した 100 通（前年度の形式の割合）を 2 回ずつ。基準案件と異常系の 24 通は 1 回。",
        "",
        "| モデル | 主要項目がすべて正しい（回ごと） | 判定・推薦まで正しい案件 | 基準・異常系 24 通 | 黙った誤り（全回） | 1 通の時間 | 1 通の費用（推定） |",
        "|---|---|---|---|---|---|---|",
        *[
            f"| {r['name']}{' **← 決め方の結果**' if r['name'] == pick_ex else ''} | {' / '.join(f'{k}/{r["docs"]}' for k in r['key'])} "
            f"| {' / '.join(r['cases'])} | {r['base']} | {r['silent']} | {r['latency']:.1f} 秒 | {r['cost']:.2f} 円 |"
            for r in ex
        ],
        "",
        "## 申請書の起草・修正",
        "",
        "基準案件の下書き 11 回・補足付きの下書き 2 回・指示での直し 31 回（プロンプト v12）。",
        "",
        "| モデル | 最初に検証を通過 | 自動の直しの後 | 人の判断が要る理由で停止 | それ以外の停止 | 指示に従った | 範囲の外を変えなかった | 1 回の時間 | 44 回の費用（推定） |",
        "|---|---|---|---|---|---|---|---|---|",
        *[
            f"| {r['name']}{' **← 既定**' if r['name'] == pick_dr else ''} | {r['first']} | {r['final']} | {r['human']} | {r['other']} "
            f"| {r['followed']} | {r['scope']} | {r['latency']:.1f} 秒 | {r['cost']:.2f} 円 |"
            for r in dr
        ],
        "",
        "「人の判断が要る理由で停止」は設計どおり（第 7 条 2 項・第 10 条・第 11 条・第 14 条の「それでもよい理由」は事実にないので、AI は書かずに記入欄を残す）。",
        "",
        "## 照会の回答の読み取り",
        "",
        "0525 のシナリオと言い回しを変えた回答 12 件（日付の書き方・税込・送料無料・確認中・英語など）。",
        "",
        "| モデル | 正しい | 読めないはずの値を補った・違う値を補った |",
        "|---|---|---|",
        *[
            f"| {r['name']}{' **← 既定**' if r['name'] == pick_iq else ''} | {r['passed']} | {r['safe']} |"
            for r in iq
        ],
        "",
        "## 決めたこと",
        "",
        f"- 見積の読み取り：決め方では **{pick_ex or '決められない（黙った誤りが出た）'}**（設定は変えていない。注記を参照）",
        f"- 申請書の起草・修正：**{pick_dr or '決められない'}**",
        f"- 照会の回答の読み取り：**{pick_iq or '決められない'}**",
        "",
        "## 注記",
        "",
        *NOTES,
        "",
    ]
    return "\n".join(out)


def main() -> None:
    OUT.write_text(render(), encoding="utf-8")
    print(OUT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
