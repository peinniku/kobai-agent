import { useEffect, useRef } from "react";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { arrivalCell, budgetCell, costCell, type Evaluation, headlineReason, orderQuotes, STATUS_LABEL, supplierCell } from "../compare/model";
import { useHighlight } from "./highlight";

const ROWS = [
  { key: "cost", label: "総額" },
  { key: "budget", label: "予算" },
  { key: "arrival", label: "着荷" },
  { key: "supplier", label: "仕入先" },
] as const;

/** 申請書を広げたときの細い比較。主要な行だけを会社ごとに縦に並べる（比較を隠さない）。 */
export function CompactCompare({ ev }: { ev: Evaluation }) {
  const { target } = useHighlight();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!target?.quote) return;
    box.current?.querySelector<HTMLElement>(`[data-quote="${CSS.escape(target.quote)}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [target]);

  return (
    <div ref={box} className="space-y-2.5">
      <h2 className="px-1 text-xs font-medium text-ink-3">見積の比較（{ev.quotes.length} 社）</h2>
      {orderQuotes(ev).map((q) => {
        const cells = {
          cost: costCell(q),
          budget: budgetCell(q, ev.budget_amount),
          arrival: arrivalCell(q, ev.desired_date),
          supplier: supplierCell(q),
        };
        const pointedQuote = target?.quote === q.id;
        return (
          <section
            key={q.id}
            data-quote={q.id}
            className={cx(
              "rounded-lg px-3 py-2.5 transition-shadow duration-200",
              q.chosen ? "bg-accent-soft" : "bg-panel ring-1 ring-line",
              pointedQuote && "shadow-[0_0_0_2px_var(--accent)]",
            )}
          >
            <div className="flex items-center gap-1.5">
              <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink" title={q.supplier.name}>
                {q.supplier.name.replace(/(株式会社|合同会社|有限会社)/g, "")}
              </span>
              <span className={cx("shrink-0 text-2xs font-medium", q.chosen ? "text-accent-ink" : "text-ink-3")}>{q.chosen ? "発注先" : STATUS_LABEL[q.status]}</span>
            </div>
            {headlineReason(q) && <div className="text-2xs text-ink-3">{headlineReason(q)}</div>}
            <dl className="mt-1.5 space-y-1">
              {ROWS.map((r) => {
                const c = cells[r.key];
                const on = pointedQuote && target?.row === r.key;
                return (
                  <div key={r.key} className={cx("-mx-1 grid grid-cols-[3.5rem_minmax(0,1fr)] items-baseline gap-2 rounded px-1 transition-colors duration-200", on && "bg-panel")}>
                    <dt className="text-2xs text-ink-3">{r.label}</dt>
                    <dd className={cx("num flex items-center gap-1 text-[13px]", on ? "font-semibold text-accent-ink" : "text-ink")}>
                      {c.verdict && c.verdict !== "pass" && <VerdictGlyph verdict={c.verdict} size={12} />}
                      <span className="truncate">{c.text}</span>
                    </dd>
                  </div>
                );
              })}
            </dl>
          </section>
        );
      })}
    </div>
  );
}
