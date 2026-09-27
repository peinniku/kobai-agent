"""抽出の評価の結果（docs/eval/runs/*.json）から、比較の表（docs/eval/m3-extraction.md）を作る。

uv run python -m app.eval.report
"""

from __future__ import annotations

import json
from typing import Any

from app.eval.extraction import RUNS, summarize

OUT = RUNS.parent / "m3-extraction.md"
ORDER = ["oracle", "pipeline", "pipeline-live"]
TITLE = {
    "oracle": "理想の読み取り手（基準線）",
    "pipeline": "既定の流れ（Flash-Lite → 問題があれば Flash）：記録から再計算",
    "pipeline-live": "既定の流れ：実際に API を呼んだ回",
}

HISTORY = """## 経緯（指示文 v1 → v2）

最初の指示文（v1）で Flash-Lite だけで読んだとき、主要項目がすべて正しい原本は 20/24、
判定・推薦まで正しい案件は 4/7 で、**黙った誤りが 4 通**あった。原因と対策：

| 誤り | 原因 | 対策 |
|---|---|---|
| 税抜の明細を税込と読み、税抜に換算して総調達コストが 1 割下がった（3 通） | 合計欄の「御見積金額（税込）」に引かれた | 指示文に税込の判断基準を明記。さらにコードで、「税込」と読んだのに原本に小計の約 1 割の消費税の行があれば換算せず「要確認」にする（上位モデルへ） |
| 「1 脚あたり 2,500 円」の組立設置の数量を 1 と読んだ | 数量が文中にない | 指示文に「1 台あたりのオプションは依頼数量」と明記 |
| 必須条件「K5×K5 A/F」を不明と読んだ（2 通） | 原本（メール）に「K5」としか書いていなかった＝**正解データの側のあいまいさ** | 原本の品名を「K5×K5 AF」にして、正解が原本から読めるようにした |

v2 では、24 通すべて主要項目が正しく、7 案件すべて判定・推薦が正解と一致した。

## 実行で分かったこと

- Gemini の API は、ときどき 504（処理が時間内に終わらない）・503（混雑）を返す。再試行で多くは通るが、通らないときは「自動で読み取れませんでした」として人に回す（誤った値は出さない）。実際の回では X-09 が 3 回続けて 504 になり、直後の再実行で読めた。
- 無料枠の上限は、Gemini 3.8 Flash が **1 日 20 回**。上位モデルへの引き上げは無料枠ではすぐに使い切る。Flash だけで 24 通を読む比較は、この上限のため今回は取れていない（有料枠にしてから M7 で行う）。
- 既定の流れでは、24 通とも最初の Flash-Lite で検証を通り、引き上げは 0 回だった。
"""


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
        "- 「記録から再計算」は、実際に API を呼んで記録した応答（`domain/replays/`）で全 24 通を読み直したもの。時間と費用は記録したときの値。",
        "",
        HISTORY,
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
