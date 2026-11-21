import type { Schemas } from "@/api/client";
import type { Verdict } from "@/components/ui/Verdict";
import { daysFrom, formatDateShort, formatNumber } from "@/lib/format";

export type Evaluation = Schemas["CaseEvaluationOut"];
export type QuoteEval = Schemas["QuoteEvalOut"];
export type Finding = QuoteEval["findings"][number];

const STATUS_ORDER = { recommended: 0, candidate: 1, needs_reason: 2, waiting: 3, excluded: 4 } as const;

/** 列の並び：推薦 → 候補（優先条件の順）→ 理由が要る → 情報待ち → 除外 */
export function orderQuotes(ev: Evaluation): QuoteEval[] {
  const byPriority = (a: QuoteEval, b: QuoteEval) => {
    const cost = (q: QuoteEval) => q.total ?? q.total_lower_bound;
    const day = (q: QuoteEval) => (q.arrival ? Date.parse(q.arrival) : Number.MAX_SAFE_INTEGER);
    return ev.recommendation.priority === "delivery" ? day(a) - day(b) || cost(a) - cost(b) : cost(a) - cost(b) || day(a) - day(b);
  };
  return [...ev.quotes].sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || byPriority(a, b));
}

export const STATUS_LABEL: Record<QuoteEval["status"], string> = {
  recommended: "推薦",
  candidate: "候補",
  needs_reason: "理由が要る",
  waiting: "情報待ち",
  excluded: "除外",
};

const find = (q: QuoteEval, rule: string) => q.findings.find((f) => f.rule_id === rule);

export type Cell = { verdict: Verdict | null; text: string; sub?: string };

/** 画面の短い言葉。条文番号は出さない（詳細はツールチップで） */
export function costCell(q: QuoteEval): Cell {
  const parts = q.breakdown.filter((i) => i.amount !== 0 || i.label === "本体");
  const sub = parts
    .map((i) => (i.amount === null ? `${i.label} 未確認` : `${i.label} ${formatNumber(i.amount)}`))
    .join(" ＋ ");
  return { verdict: q.total === null ? "missing" : null, text: q.total === null ? `${formatNumber(q.total_lower_bound)}円〜` : `${formatNumber(q.total)}円`, sub };
}

export function budgetCell(q: QuoteEval, budget: number): Cell {
  const f = find(q, "R-A5");
  if (q.total === null) return { verdict: f?.result === "fail" ? "fail" : "missing", text: f?.result === "fail" ? "超過が確定" : "総額が確定してから判定" };
  const diff = q.total - budget;
  return diff > 0
    ? { verdict: "fail", text: `${formatNumber(diff)}円 超過` }
    : { verdict: "pass", text: `予算内`, sub: `残り ${formatNumber(-diff)}円` };
}

export function arrivalCell(q: QuoteEval, desired: string): Cell {
  const f = find(q, "R-B3");
  if (!q.arrival) return { verdict: "missing", text: "記載なし", sub: "照会して確認します" };
  const slack = daysFrom(q.arrival, desired);
  const sub = slack >= 0 ? `希望納期の ${slack} 日前` : `希望納期を ${-slack} 日過ぎる`;
  if (f?.result === "fail") return { verdict: "fail", text: formatDateShort(q.arrival), sub };
  if (f?.result === "warn") return { verdict: "warn", text: formatDateShort(q.arrival), sub: `出荷日から推定・${sub}` };
  return { verdict: "pass", text: formatDateShort(q.arrival), sub };
}

export function supplierCell(q: QuoteEval): Cell {
  const f = find(q, "R-B2");
  const b1 = find(q, "R-B1");
  if (b1?.result === "fail") return { verdict: "fail", text: q.supplier.status === "suspended" ? "取引停止中" : "品類の取扱いなし" };
  const text = `評価 ${q.supplier.rank}・遵守率 ${q.supplier.on_time_rate}%`;
  return f?.result === "fail" ? { verdict: "fail", text, sub: "基準（85%）に届かない" } : { verdict: "pass", text };
}

export function requirementCell(q: QuoteEval): Cell {
  const f = find(q, "R-B8");
  if (f?.result === "fail") return { verdict: "fail", text: "満たせない条件あり", sub: f.message };
  if (f?.result === "missing") return { verdict: "missing", text: "満たすか不明", sub: f.message };
  const added = q.options.filter((o) => o.required_for);
  if (!added.length) return { verdict: "pass", text: "本体で満たす" };
  return {
    verdict: "pass",
    text: `${added.map((o) => o.name).join("・")}を追加`,
    sub: `+${formatNumber(added.reduce((n, o) => n + o.unit_price * o.quantity, 0))}円（総額に含む）`,
  };
}

/** 上の 5 項目に入らない、気にしておくこと（短い言葉で） */
export function otherNotes(q: QuoteEval): { verdict: Verdict; text: string }[] {
  const out: { verdict: Verdict; text: string }[] = [];
  for (const f of q.findings) {
    if (f.result === "pass" || f.result === "na") continue;
    switch (f.rule_id) {
      case "R-B4":
        if (f.result === "warn") out.push({ verdict: "warn", text: `単価が標準の ${f.message.match(/の (\d+)%/)?.[1] ?? "120超"}%（理由の記載が必要）` });
        break;
      case "R-B5":
        out.push({ verdict: "warn", text: "最小ロットで大きく余る" });
        break;
      case "R-B6":
        if (!q.missing_fields.every((m) => m === "delivery" || m === "shipping")) out.push({ verdict: "missing", text: "記載の足りない項目あり" });
        break;
      case "R-B7":
        out.push({ verdict: "fail", text: "見積の有効期限が切れている" });
        break;
      case "R-B9":
        out.push({ verdict: "warn", text: "小計に誤記（明細の合計を採用）" });
        break;
    }
  }
  const moq = find(q, "R-B5");
  if (moq?.result === "pass" && moq.message.startsWith("最小ロット")) out.push({ verdict: "warn", text: moq.message.split("。")[0]! });
  if (q.missing_fields.includes("shipping")) out.push({ verdict: "missing", text: "送料の記載なし" });
  return out;
}

/** 理由を書けば選べる不適合（仕入先の評価・納期）を、平易な言葉で */
function overridden(q: QuoteEval): string[] {
  const what = { "R-B2": "評価が基準に届かない", "R-B3": "希望納期に間に合わない" } as Record<string, string>;
  return q.findings.filter((f) => f.result === "fail" && what[f.rule_id]).map((f) => what[f.rule_id]!);
}

/** 発注先に選べるか、選べないならなぜかを 1 行で（選択の行に出す）。選べて何も要らなければ null */
export function selectNote(q: QuoteEval): { selectable: boolean; text: string } | null {
  if (q.status === "needs_reason") return { selectable: true, text: `選べます。申請書に、${overridden(q).join("・")}のに選ぶ理由が要ります` };
  if (q.selectable) return null;
  if (q.status === "waiting") return { selectable: false, text: `${headlineReason(q)}ため、照会してから選べます` };
  return { selectable: false, text: `${headlineReason(q)}のため選べません` };
}

/** 除外・理由が要る・情報待ちの理由を 1 行で（列の見出しに出す） */
export function headlineReason(q: QuoteEval): string | null {
  if (q.status === "excluded" || q.status === "needs_reason") {
    const reasons: string[] = [];
    if (find(q, "R-A5")?.result === "fail") reasons.push("予算超過");
    if (find(q, "R-B2")?.result === "fail") reasons.push("評価が基準未満");
    if (find(q, "R-B1")?.result === "fail") reasons.push("取引できない");
    if (find(q, "R-B3")?.result === "fail") reasons.push("納期に遅れる");
    if (find(q, "R-B7")?.result === "fail") reasons.push("有効期限切れ");
    if (find(q, "R-B8")?.result === "fail") reasons.push("必須条件を満たせない");
    return reasons.join("・") || "規程を満たさない";
  }
  if (q.status === "waiting") {
    const labels = { delivery: "納期", shipping: "送料" } as Record<string, string>;
    return `${q.missing_fields.map((m) => labels[m] ?? m).join("・")}の記載がない`;
  }
  return null;
}
