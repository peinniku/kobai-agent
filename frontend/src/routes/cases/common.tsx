import { cx } from "@/lib/cx";
import { dueLabel, formatDateShort } from "@/lib/format";

const CLOSED = new Set(["approved", "withdrawn", "out_of_scope"]);

export const isOpen = (status: string) => !CLOSED.has(status);

export function DueDate({ today, date, status }: { today: string; date: string; status: string }) {
  const due = dueLabel(today, date);
  return (
    <span className="inline-flex flex-col leading-tight">
      <span className="num whitespace-nowrap text-ink">{formatDateShort(date)}</span>
      {isOpen(status) && <span className={cx("text-2xs", due.tone === "fail" ? "font-medium text-ink" : "text-ink-3")}>{due.text}</span>}
    </span>
  );
}

/** 「あと n 日」「n 日超過」だけを出す（期限の近さは色でなく太さで） */
export function DueText({ today, date }: { today: string; date: string }) {
  const due = dueLabel(today, date);
  return <span className={cx("ml-2 text-xs", due.tone === "muted" ? "text-ink-3" : "font-medium text-ink")}>{due.text}</span>;
}

export function CaseNo({ value, className }: { value: string; className?: string }) {
  return <span className={cx("num font-mono text-xs whitespace-nowrap text-ink-3", className)}>{value}</span>;
}
