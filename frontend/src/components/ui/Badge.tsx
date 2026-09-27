import { Check, CircleDashed, Clock3, FileSearch, Inbox, MailQuestion, PenLine, RotateCcw, Ban, CircleSlash } from "lucide-react";
import type { ReactNode } from "react";
import { cx } from "@/lib/cx";

/** 中立のラベル。状態・形式・品類などに使う。色は付けない（色は判定専用）。 */
export function Tag({ children, className, wrap }: { children: ReactNode; className?: string; wrap?: boolean }) {
  return (
    <span
      className={cx(
        "inline-flex max-w-full items-center rounded-md border border-line bg-panel-2 px-1.5 text-xs text-ink-2",
        wrap ? "py-0.5 leading-4" : "h-[22px] whitespace-nowrap",
        className,
      )}
    >
      {children}
    </span>
  );
}

const STATUS_ICON = {
  received: Inbox,
  collecting: Clock3,
  comparing: FileSearch,
  inquiring: MailQuestion,
  drafting: PenLine,
  pending_approval: Clock3,
  returned: RotateCcw,
  approved: Check,
  withdrawn: Ban,
  out_of_scope: CircleSlash,
} as const;

/** 案件の状態。判定色は使わず、アイコンと濃淡で示す（承認待ち・承認済みだけ墨で強調）。 */
export function StatusBadge({ status, label }: { status: string; label: string }) {
  const Icon = STATUS_ICON[status as keyof typeof STATUS_ICON] ?? CircleDashed;
  const strong = status === "approved" || status === "pending_approval";
  return (
    <span
      className={cx(
        "inline-flex h-6 items-center gap-1.5 rounded-full pr-2.5 pl-2 text-xs font-medium whitespace-nowrap",
        strong ? "bg-ink text-on-ink" : "border border-line-2 bg-panel text-ink-2",
      )}
    >
      <Icon className="size-3.5" aria-hidden strokeWidth={2.2} />
      {label}
    </span>
  );
}
