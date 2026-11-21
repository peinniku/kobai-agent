import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { Schemas } from "@/api/client";
import { useCrumbs } from "@/components/shell/crumbs";
import { Tag } from "@/components/ui/Badge";
import { Meter } from "@/components/ui/Meter";
import { PageTitle } from "@/components/ui/Panel";
import { ErrorState, RowsSkeleton } from "@/components/ui/States";
import { VerdictGlyph, VerdictPill } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";

export const ON_TIME_THRESHOLD = 85;

export function OnTime({ s }: { s: Schemas["SupplierOut"] }) {
  const ev = s.evaluation;
  if (!ev) return <span className="text-ink-3">—</span>;
  return (
    <div className="flex items-center gap-3">
      <span className={cx("num inline-flex w-16 shrink-0 items-center justify-end gap-1 text-sm whitespace-nowrap", ev.meets_threshold ? "text-ink" : "font-semibold text-fail-ink")}>
        {!ev.meets_threshold && <VerdictGlyph verdict="fail" size={12} title="基準未満" />}
        {ev.on_time_rate}%
      </span>
      <Meter
        className="w-28"
        value={ev.on_time_rate}
        max={100}
        threshold={ON_TIME_THRESHOLD}
        tone={ev.meets_threshold ? "accent" : "fail"}
        label={`納期遵守率 ${ev.on_time_rate}%（基準 ${ON_TIME_THRESHOLD}%）`}
      />
    </div>
  );
}

/** 選定できるかどうか（第 6 条・第 10 条） */
export function Selectable({ s }: { s: Schemas["SupplierOut"] }): React.ReactNode {
  if (s.status === "suspended") return <VerdictPill verdict="fail">取引停止</VerdictPill>;
  if (s.evaluation && !s.evaluation.meets_threshold) return <VerdictPill verdict="fail">評価基準未満</VerdictPill>;
  return null;
}

export function SuppliersPage() {
  useCrumbs(["仕入先"], "suppliers");
  const suppliers = useQuery(q.suppliers());
  return (
    <>
      <PageTitle title="仕入先" />
      <div className="relative overflow-hidden rounded-xl bg-panel shadow-card">
        {suppliers.isPending ? (
          <RowsSkeleton rows={8} />
        ) : suppliers.isError ? (
          <ErrorState error={suppliers.error} onRetry={() => suppliers.refetch()} />
        ) : (
          <>
          {/* スマホ：表をやめて 1 社 1 行に */}
          <ul className="md:hidden">
            {suppliers.data.map((s) => (
              <li key={s.code} className="border-t border-line first:border-t-0">
                <Link to="/suppliers/$code" params={{ code: s.code }} className="block px-4 py-3.5 active:bg-panel-2">
                  <div className="flex items-start justify-between gap-3">
                    <span className="min-w-0 font-medium text-ink">{s.name}</span>
                    <Selectable s={s} />
                  </div>
                  <div className="num mt-1 text-xs text-ink-2">
                    評価 {s.rank}・納期遵守率 {s.evaluation?.on_time_rate ?? "—"}%
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {s.categories.map((c) => (
                      <Tag key={c.code}>{c.name}</Tag>
                    ))}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
          <div className="hidden overflow-x-auto md:block">
          <table className="w-full min-w-[820px] text-sm">
            <thead>
              <tr className="text-left text-xs text-ink-3">
                <th className="px-5 py-3 font-medium">仕入先</th>
                <th className="px-4 py-3 font-medium">取扱品類</th>
                <th className="px-4 py-3 text-center font-medium">評価</th>
                <th className="px-4 py-3 font-medium">納期遵守率（基準 85%）</th>
                <th className="px-5 py-3 font-medium"><span className="sr-only">注意</span></th>
              </tr>
            </thead>
            <tbody>
              {suppliers.data.map((s) => (
                <tr key={s.code} className="group relative border-t border-line transition-colors duration-150 hover:bg-panel-2">
                  <td className="px-5 py-3.5">
                    <Link to="/suppliers/$code" params={{ code: s.code }} className="font-medium text-ink after:absolute after:inset-0">
                      {s.name}
                    </Link>
                    <div className="font-mono text-xs text-ink-3">{s.code}</div>
                  </td>
                  <td className="px-4 py-3.5">
                    <div className="flex flex-wrap gap-1">
                      {s.categories.map((c) => (
                        <Tag key={c.code}>{c.name}</Tag>
                      ))}
                    </div>
                  </td>
                  <td className="px-4 py-3.5 text-center text-base font-semibold text-ink">{s.rank}</td>
                  <td className="px-4 py-3.5">
                    <OnTime s={s} />
                  </td>
                  <td className="px-5 py-3.5">
                    <Selectable s={s} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          </>
        )}
      </div>
    </>
  );
}
