import { useQuery } from "@tanstack/react-query";
import { useCrumbs } from "@/components/shell/crumbs";
import { Meter } from "@/components/ui/Meter";
import { PageTitle } from "@/components/ui/Panel";
import { ErrorState, RowsSkeleton } from "@/components/ui/States";
import { formatNumber, formatPercent } from "@/lib/format";
import { q } from "@/lib/queries";

const man = (yen: number) => `${formatNumber(Math.round(yen / 10_000))}万円`;

export function BudgetsPage() {
  useCrumbs(["予算"], "budgets");
  const b = useQuery(q.budgets());
  const total = (b.data ?? []).reduce((a, r) => ({ annual: a.annual + r.annual_amount, spent: a.spent + r.executed_amount }), { annual: 0, spent: 0 });
  return (
    <>
      <PageTitle title="予算" meta={b.data?.[0] ? `${b.data[0].fiscal_year} 年度` : undefined} />
      <div className="relative overflow-x-auto rounded-xl bg-panel shadow-card">
        {b.isPending ? (
          <RowsSkeleton rows={7} />
        ) : b.isError ? (
          <ErrorState error={b.error} onRetry={() => b.refetch()} />
        ) : (
          <table className="w-full min-w-[680px] text-sm">
            <thead>
              <tr className="text-left text-xs text-ink-3">
                <th className="px-5 py-3 font-medium">科目</th>
                <th className="w-[34%] px-4 py-3 font-medium">消化率</th>
                <th className="px-4 py-3 text-right font-medium">執行額</th>
                <th className="px-4 py-3 text-right font-medium">年間予算</th>
                <th className="px-5 py-3 text-right font-medium">残り</th>
              </tr>
            </thead>
            <tbody>
              {b.data.map((r) => (
                <tr key={r.name} className="border-t border-line">
                  <td className="px-5 py-3.5 font-medium text-ink">{r.name}</td>
                  <td className="px-4 py-3.5">
                    <div className="flex items-center gap-3">
                      <Meter value={r.rate} label={`${r.name}の消化率`} tone={r.rate > 1 ? "fail" : "accent"} />
                      <span className="num w-12 text-right text-xs text-ink-2">{formatPercent(r.rate)}</span>
                    </div>
                  </td>
                  <td className="num px-4 py-3.5 text-right text-ink">{man(r.executed_amount)}</td>
                  <td className="num px-4 py-3.5 text-right text-ink-2">{man(r.annual_amount)}</td>
                  <td className="num px-5 py-3.5 text-right text-ink-2">{man(r.annual_amount - r.executed_amount)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t border-line-2 font-semibold">
                <td className="px-5 py-3.5 text-ink">合計</td>
                <td className="num px-4 py-3.5 text-xs text-ink-2">{total.annual ? formatPercent(total.spent / total.annual) : "—"}</td>
                <td className="num px-4 py-3.5 text-right text-ink">{man(total.spent)}</td>
                <td className="num px-4 py-3.5 text-right text-ink">{man(total.annual)}</td>
                <td className="num px-5 py-3.5 text-right text-ink">{man(total.annual - total.spent)}</td>
              </tr>
            </tfoot>
          </table>
        )}
      </div>
    </>
  );
}
