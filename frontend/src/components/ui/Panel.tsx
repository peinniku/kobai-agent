import type { ReactNode } from "react";
import { cx } from "@/lib/cx";

/** 白い面。見出しと右側の操作を持てる。入れ子にしない。flush は行が端まで届く一覧用（左右の余白を行側で持つ）。 */
export function Panel({ title, meta, action, children, className, bodyClassName, flush = false }: {
  title?: ReactNode;
  meta?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  flush?: boolean;
}) {
  return (
    <section className={cx("rounded-xl bg-panel shadow-card", className)}>
      {(title || action) && (
        <header className="flex min-h-12 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-5 pt-3.5 pb-2">
          <div className="flex min-w-0 items-baseline gap-2.5">
            {title && <h2 className="text-base font-semibold text-ink">{title}</h2>}
            {meta && <span className="text-xs text-ink-3">{meta}</span>}
          </div>
          {action}
        </header>
      )}
      <div className={cx(flush ? "pb-1.5" : "px-5 pb-5", !(title || action) && "pt-5", bodyClassName)}>{children}</div>
    </section>
  );
}

export function PageTitle({ title, meta, actions }: { title: ReactNode; meta?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-[-0.01em] text-ink">{title}</h1>
        {meta && <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-2">{meta}</div>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

/** 定義リスト（ラベル：値） */
export function Fields({ items, className }: { items: [ReactNode, ReactNode][]; className?: string }) {
  return (
    <dl className={cx("grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-3 text-sm", className)}>
      {items.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-ink-3">{k}</dt>
          <dd className="min-w-0 text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}
