"""申請書エージェントの評価の結果（docs/eval/runs/drafting/*.json）から docs/eval/m4-drafting.md を作る。

uv run python -m app.eval.drafting_report
"""

from __future__ import annotations

import json
from typing import Any

from app.eval.drafting import RUNS, summarize

OUT = RUNS.parents[1] / "m4-drafting.md"
ORDER = ["lite", "replay", "lite-v9", "lite-v8", "flash"]
TITLE = {
    "lite-v9": "Flash-Lite・指示文 v9（一つ前の版）",
    "lite-v8": "Flash-Lite・指示文 v8",
    "lite": "Flash-Lite・指示文 v10（既定）：実際に API を呼んだ回",
    "flash": "Flash：下書きの場面だけ（無料枠が 1 日 20 回のため）",
    "replay": "Flash-Lite・指示文 v10：記録から再計算（デモ・CI と同じ流れ、後処理の修正を含む）",
}
SCENARIO = {
    "draft": "推薦どおり",
    "draft-alt": "推薦以外を選ぶ",
    "draft-hint": "理由を指示で渡す",
    "revise": "指示で直す",
}

NOTES = """- **検証**はコードだけで行う（R-D1。本文の数字・日付・社名を事実の一覧と照らす、必要な理由の欄に必要な事実を引用しているか、記入欄が残っていないか）。AI に自己評価させない。
- **自動の直し**：最初の下書きが検証で止まったとき、指摘を渡して 1 回だけ書き直させる。
- **人の判断が要る理由で止まった**：第 7 条 2 項（見積 1 社）・第 10 条・第 11 条・第 14 条（標準単価の 120% 超）の「それでもこの発注でよい」という判断は事実の一覧にない。
  AI は事実の部分だけを書いて「【理由を書いてください】」を残し、提出は検証で止まる（設計どおり）。担当者が起草の前に指示で理由を渡すか、本文を直接直す。
- **指示に従ったか**は、機械で見られる範囲で見る：「簡潔に」は文字数が減ったか、「納期の根拠を先に」は選定理由の最初の文が納期の話か、
  「です・ます調で」はすべての文が丁寧体か、「非選定理由は 1 文で」は各欄が 1 文か、差し戻しコメントは指摘の欄に反映されたか。
  **範囲の外**は、指示と関係のない欄が変わった件数。
- **事実にない数字・日付・社名、「承認を得た」などの主張**は、検証がすべて止める。すり抜け（検証を通ったのに事実と違う）は、下の本文をすべて人が読んで確かめる。
- 費用は有料枠の単価（`backend/app/llm/pricing.yaml`）での推定。無料枠で動かした場合の実費は 0 円。"""


def _load() -> dict[str, dict[str, Any]]:
    runs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in RUNS.glob("*.json")}
    return dict(sorted(runs.items(), key=lambda kv: ORDER.index(kv[0]) if kv[0] in ORDER else 99))


def _verdict(r: dict[str, Any]) -> str:
    if r["error"]:
        return f"失敗：{r['error'][:60]}"
    if r["final_ok"]:
        v = "検証を通過"
        if r["scenario"] != "revise" and not r["first_ok"]:
            v += "（自動で直した）"
    elif r["needs_human"]:
        v = "人の判断が要る理由で停止"
    else:
        v = "**検証で停止**：" + "、".join(b.split(":", 2)[-1] for b in r["final_blocks"])
    if r["followed"] is False:
        v += "・**指示に従っていない**"
    if r["out_of_scope"]:
        v += f"・範囲の外が変わった（{', '.join(r['out_of_scope'])}）"
    return v


def _body(b: dict[str, Any]) -> list[str]:
    out = [f"- 選定理由：{b.get('selection_reason', '')}"]
    out += [f"- 非選定理由 {k}：{v}" for k, v in b.get("non_selection", {}).items()]
    out += [f"- 理由 {k}：{v}" for k, v in b.get("special_reasons", {}).items()]
    return out


def render(runs: dict[str, dict[str, Any]], history: str) -> str:
    out = [
        "# M4 申請書エージェントの評価",
        "",
        "> `uv run python -m app.eval.drafting` の結果から `uv run python -m app.eval.drafting_report` で作る。手で直さない（経緯の節を除く）。",
        "> 案件の文脈はアプリと同じ道（データベースの案件 → 事実の一覧）で作る。記録（`domain/replays/draft`・`revise`）はデモでそのまま流れる。",
        "",
        "## まとめ",
        "",
        "| 回 | 下書き：最初に検証を通過 | 自動の直しの後 | 人の判断が要る理由で停止 | それ以外の停止 | 理由を指示で渡して書けた | 指示で直す：従った | 範囲の外を変えなかった | 呼び出し | 1 回の平均時間 | 費用（有料枠の単価で推定） |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, run in runs.items():
        s = summarize(run)
        cost = "0 円（記録から）" if run["mode"] == "replay" else f"約 {s['cost_total_jpy']:.1f} 円"
        out.append(
            f"| {TITLE.get(name, name)} | {s['first_ok']}/{s['drafts']} | {s['final_ok']}/{s['drafts']} "
            f"| {s['stopped_for_human_reason']} | {s['other_failures']} | {s['hints_used']}/{s['hints']} "
            f"| {s['followed']}/{s['revisions']} | {s['in_scope']}/{s['revisions']} | {s['calls']} "
            f"| {s['latency_avg_s']:.1f} 秒 | {cost} |"
        )
    out += ["", NOTES, "", history.strip(), ""]
    for name, run in runs.items():
        skipped = "、".join(run.get("skipped", [])) or "なし"
        out += [
            f"## {TITLE.get(name, name)}",
            "",
            f"モデル：`{run['label']}`・指示文 {run['prompt_version']}・{run['ran_at']}・申請書を作らない案件（選べる見積がない）：{skipped}",
            "",
            "| 案件 | 場面 | 発注先 | 指示 | 結果 | メモ | 時間 |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in run["runs"]:
            instr = (r["instruction"] or "—").replace(
                "決裁者の差し戻しコメントを反映して直す：", "差し戻し："
            )
            out.append(
                f"| {r['case']} | {SCENARIO[r['scenario']]} | {r['quote']} | {instr} | {_verdict(r)} "
                f"| {r['note']} | {r['latency_ms'] / 1000:.1f} 秒 |"
            )
        if name == "lite" and "replay" in runs:
            out += ["", "本文は下の「記録から再計算」と同じ（記録した応答そのもの）。", ""]
            continue
        out += ["", "### 本文（人が読んで確かめる）", ""]
        for r in run["runs"]:
            if r["error"] or not r["body"]:
                continue
            instr = f"・{r['instruction']}" if r["instruction"] else ""
            out += [
                f"#### {r['case']}・{SCENARIO[r['scenario']]}・{r['quote']}{instr}",
                "",
                *_body(r["body"]),
                "",
            ]
    return "\n".join(out) + "\n"


def main() -> None:
    history = ""
    if OUT.exists():  # 経緯の節（人が書く）は残す
        text = OUT.read_text(encoding="utf-8")
        start = text.find("## 経緯")
        if start >= 0:
            end = text.find("\n## ", start + 1)
            history = text[start:end] if end >= 0 else text[start:]
    OUT.write_text(render(_load(), history), encoding="utf-8")
    print(f"{OUT} を書きました")


if __name__ == "__main__":
    main()
