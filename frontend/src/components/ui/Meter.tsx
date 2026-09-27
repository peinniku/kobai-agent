import { cx } from "@/lib/cx";

/** 横棒のメーター。threshold で基準線（例：納期遵守率 85%）を引く。 */
export function Meter({ value, max = 1, threshold, tone = "ink", label, className }: {
  value: number;
  max?: number;
  threshold?: number;
  tone?: "ink" | "accent" | "pass" | "warn" | "fail";
  label: string;
  className?: string;
}) {
  const pct = Math.max(0, Math.min(1, value / max)) * 100;
  const bar = { ink: "bg-ink", accent: "bg-accent", pass: "bg-pass", warn: "bg-warn", fail: "bg-fail" }[tone];
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value} className={cx("relative h-1.5 w-full rounded-full bg-sunken", className)}>
      <div className={cx("grow-x h-full rounded-full", bar)} style={{ width: `${pct}%` }} />
      {threshold !== undefined && (
        <div aria-hidden className="absolute -top-[3px] h-3 w-0.5 rounded-full bg-ink-2" style={{ left: `calc(${(threshold / max) * 100}% - 1px)` }} />
      )}
    </div>
  );
}
