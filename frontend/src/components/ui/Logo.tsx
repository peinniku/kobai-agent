import { cx } from "@/lib/cx";

/**
 * 製品の記号：重なった 3 枚の見積。手前の 1 枚だけが藍の実色で、「並べた中から選んだ 1 社」を表す。
 * 色は currentColor（既定は accent）なので、テーマに合わせて明るさが変わる。
 */
export function Logo({ size = 26, className }: { size?: number; className?: string }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden className={cx("shrink-0 text-accent", className)}>
      <rect x="3" y="10" width="15" height="19" rx="3.5" fill="currentColor" fillOpacity="0.22" />
      <rect x="8.5" y="6.5" width="15" height="19" rx="3.5" fill="currentColor" fillOpacity="0.22" />
      <rect x="14" y="3" width="15" height="19" rx="3.5" fill="currentColor" />
    </svg>
  );
}
