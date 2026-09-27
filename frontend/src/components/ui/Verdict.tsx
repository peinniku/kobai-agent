import type { ReactNode } from "react";
import { cx } from "@/lib/cx";

export type Verdict = "pass" | "warn" | "fail" | "missing" | "out_of_scope" | "na";

export const VERDICT_LABEL: Record<Verdict, string> = {
  pass: "適合",
  warn: "要確認",
  fail: "不適合",
  missing: "情報不足",
  out_of_scope: "対象外",
  na: "対象なし",
};

/**
 * 判定の記号。色に加えて形で区別する（色覚に頼らない）：
 * 適合＝丸にチェック、要確認＝三角、不適合＝角丸の四角にバツ、情報不足＝点線の輪、対象なし＝短い線。
 */
export function VerdictGlyph({ verdict, size = 16, className, title }: { verdict: Verdict; size?: number; className?: string; title?: string }) {
  const common = { width: size, height: size, viewBox: "0 0 16 16", className: cx("shrink-0", className), "aria-hidden": title ? undefined : true, role: title ? "img" : undefined, "aria-label": title };
  switch (verdict) {
    case "pass":
      return (
        <svg {...common}>
          <circle cx="8" cy="8" r="7" fill="var(--pass)" />
          <path d="M4.9 8.2l2.1 2.1 4.1-4.4" fill="none" stroke="var(--panel)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      );
    case "warn":
      return (
        <svg {...common}>
          <path d="M6.7 2.2a1.5 1.5 0 0 1 2.6 0l5.5 9.6A1.5 1.5 0 0 1 13.5 14h-11a1.5 1.5 0 0 1-1.3-2.2z" fill="var(--warn)" />
          <path d="M8 5.8v3.4" stroke="var(--panel)" strokeWidth="1.7" strokeLinecap="round" />
          <circle cx="8" cy="11.4" r="0.95" fill="var(--panel)" />
        </svg>
      );
    case "fail":
    case "out_of_scope":
      return (
        <svg {...common}>
          <rect x="1.5" y="1.5" width="13" height="13" rx="3.2" fill="var(--fail)" />
          <path d="M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8" stroke="var(--panel)" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      );
    case "missing":
      return (
        <svg {...common}>
          <circle cx="8" cy="8" r="6.2" fill="none" stroke="var(--info)" strokeWidth="1.8" strokeDasharray="2.6 2.1" />
          <circle cx="8" cy="8" r="1.6" fill="var(--info)" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <path d="M5 8h6" stroke="var(--line-2)" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      );
  }
}

const SOFT: Record<Verdict, string> = {
  pass: "bg-pass-soft text-pass-ink",
  warn: "bg-warn-soft text-warn-ink",
  fail: "bg-fail-soft text-fail-ink",
  out_of_scope: "bg-fail-soft text-fail-ink",
  missing: "bg-info-soft text-info-ink",
  na: "bg-sunken text-ink-3",
};

export const VERDICT_INK: Record<Verdict, string> = {
  pass: "text-pass-ink",
  warn: "text-warn-ink",
  fail: "text-fail-ink",
  out_of_scope: "text-fail-ink",
  missing: "text-info-ink",
  na: "text-ink-3",
};

export function VerdictPill({ verdict, children, className }: { verdict: Verdict; children?: ReactNode; className?: string }) {
  return (
    <span className={cx("inline-flex h-6 items-center gap-1.5 rounded-full pr-2.5 pl-1.5 text-xs font-medium whitespace-nowrap", SOFT[verdict], className)}>
      <VerdictGlyph verdict={verdict} size={14} />
      {children ?? VERDICT_LABEL[verdict]}
    </span>
  );
}
