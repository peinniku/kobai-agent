import type { Schemas } from "@/api/client";
import { cx } from "@/lib/cx";

type Overview = Schemas["CaseOverviewOut"];
type Summary = Schemas["CaseSummaryOut"];

export type NextStep = { label: string; tone: "accent" | "info" | "warn" | "fail" | "neutral" };

/** 案件の状態と判定から、購買担当が次にやることを 1 語で */
export function nextStep(c: Summary, o?: Overview): NextStep {
  // 提出の後は、購買担当にやることはない（状態の札と同じ言葉は繰り返さない）
  if (c.status === "pending_approval") return { label: "決裁を待つ", tone: "neutral" };
  if (c.status === "approved") return { label: "発注へ", tone: "neutral" };
  if (c.status === "returned") return { label: "差し戻しを直す", tone: "warn" };
  if (c.status === "inquiring") return { label: "照会の回答待ち", tone: "neutral" };
  if (c.status === "drafting") return { label: "申請書を仕上げる", tone: "accent" };
  if (!o) return { label: "…", tone: "neutral" };
  if (o.out_of_scope) return { label: "対象外として取り下げる", tone: "fail" };
  if (c.status === "received" && o.quotes === 0) return { label: "見積を依頼する", tone: "accent" };
  if (o.quotes === 0) return { label: "見積の回答待ち", tone: "neutral" };
  if (o.hold) return { label: "仕入先に照会する", tone: "info" };
  if (o.attention.length) return { label: "理由を確かめて申請へ", tone: "warn" };
  return { label: "申請書を作る", tone: "accent" };
}

const TONE: Record<NextStep["tone"], string> = {
  accent: "bg-accent-soft text-accent-ink",
  info: "bg-info-soft text-info-ink",
  warn: "bg-warn-soft text-warn-ink",
  fail: "bg-fail-soft text-fail-ink",
  neutral: "bg-sunken text-ink-2",
};

export function NextChip({ step, className }: { step: NextStep; className?: string }) {
  return (
    <span className={cx("inline-flex h-6 items-center rounded-full px-2.5 text-xs font-medium whitespace-nowrap", TONE[step.tone], className)}>
      {step.label}
    </span>
  );
}
