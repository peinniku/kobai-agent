import { useQuery } from "@tanstack/react-query";
import { PenLine } from "lucide-react";
import { Fragment, useState } from "react";
import type { Schemas } from "@/api/client";
import { useAuth } from "@/lib/auth";
import { MasterEditor, MasterHistory, SavedNote } from "./MasterEditor";
import { Panel } from "@/components/ui/Panel";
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
  const { user } = useAuth();
  const admin = user?.role === "admin";
  const [editing, setEditing] = useState<string | null>(null);
  const [saved, setSaved] = useState<Schemas["MasterPreviewOut"] | null>(null);
  const total = (b.data ?? []).reduce((a, r) => ({ annual: a.annual + r.annual_amount, spent: a.spent + r.executed_amount }), { annual: 0, spent: 0 });
  return (
    <>
      <PageTitle title="予算" meta={b.data?.[0] ? `${b.data[0].fiscal_year} 年度` : undefined} />
      {saved && (
        <div className="mb-5">
          <SavedNote p={saved} onClose={() => setSaved(null)} />
        </div>
      )}
      <div className="relative overflow-x-auto rounded-xl bg-panel shadow-card">
        {b.isPending ? (
          <RowsSkeleton rows={7} />
        ) : b.isError ? (
          <ErrorState error={b.error} onRetry={() => b.refetch()} />
        ) : (
          <table className="w-full text-sm sm:min-w-[680px]">
            <thead>
              <tr className="text-left text-xs text-ink-3">
                <th className="px-5 py-3 font-medium">科目</th>
                <th className="px-4 py-3 font-medium sm:w-[34%]">消化率</th>
                <th className="hidden px-4 py-3 text-right font-medium sm:table-cell">執行額</th>
                <th className="hidden px-4 py-3 text-right font-medium sm:table-cell">年間予算</th>
                <th className="px-5 py-3 text-right font-medium">残り</th>
                {admin && <th className="w-36 px-5 py-3"><span className="sr-only">操作</span></th>}
              </tr>
            </thead>
            <tbody>
              {b.data.map((r) => (
                <Fragment key={r.name}>
                <tr className="border-t border-line">
                  <td className="px-5 py-3.5 font-medium text-ink">{r.name}</td>
                  <td className="px-4 py-3.5">
                    <div className="flex items-center gap-3">
                      <Meter value={r.rate} label={`${r.name}の消化率`} tone={r.rate > 1 ? "fail" : "accent"} />
                      <span className="num w-12 text-right text-xs text-ink-2">{formatPercent(r.rate)}</span>
                    </div>
                  </td>
                  <td className="num hidden px-4 py-3.5 text-right text-ink sm:table-cell">{man(r.executed_amount)}</td>
                  <td className="num hidden px-4 py-3.5 text-right text-ink-2 sm:table-cell">{man(r.annual_amount)}</td>
                  <td className="num px-5 py-3.5 text-right text-ink-2">{man(r.annual_amount - r.executed_amount)}</td>
                  {admin && (
                    <td className="px-5 py-3.5 text-right">
                      {editing !== r.name && (
                        <button type="button" onClick={() => { setSaved(null); setEditing(r.name); }} className="press inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium whitespace-nowrap text-accent-ink hover:bg-accent-soft">
                          <PenLine className="size-3.5" aria-hidden />
                          <span className="hidden sm:inline">年間予算を</span>直す
                        </button>
                      )}
                    </td>
                  )}
                </tr>
                {editing === r.name && (
                  <tr>
                    <td colSpan={6} className="border-t border-line bg-panel-2/60 px-5 py-4">
                      <BudgetForm name={r.name} annual={r.annual_amount} onCancel={() => setEditing(null)} onSaved={(x) => { setEditing(null); setSaved(x); }} />
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t border-line-2 font-semibold">
                <td className="px-5 py-3.5 text-ink">合計</td>
                <td className="num px-4 py-3.5 text-xs text-ink-2">{total.annual ? formatPercent(total.spent / total.annual) : "—"}</td>
                <td className="num hidden px-4 py-3.5 text-right text-ink sm:table-cell">{man(total.spent)}</td>
                <td className="num hidden px-4 py-3.5 text-right text-ink sm:table-cell">{man(total.annual)}</td>
                <td className="num px-5 py-3.5 text-right text-ink">{man(total.annual - total.spent)}</td>
                {admin && <td aria-hidden />}
              </tr>
            </tfoot>
          </table>
        )}
      </div>
      {admin && (
        <Panel title="変更の記録" className="mt-5">
          <MasterHistory kind="budget" />
          <p className="text-xs text-ink-3 only:block [&:not(:only-child)]:hidden">まだ変更はありません。</p>
        </Panel>
      )}
    </>
  );
}

function BudgetForm({ name, annual, onCancel, onSaved }: { name: string; annual: number; onCancel: () => void; onSaved: (r: Schemas["MasterPreviewOut"]) => void }) {
  const [v, setV] = useState(String(Math.round(annual / 10_000)));
  const n = Number(v.replace(/[,，]/g, "")) * 10_000;
  const valid = Number.isFinite(n) && n > 0 && Number.isInteger(n);
  const changes: Record<string, unknown> = valid && n !== annual ? { annual_amount: n } : {};
  return (
    <MasterEditor kind="budget" itemKey={name} changes={changes} onCancel={onCancel} onSaved={onSaved}>
      <label className="block max-w-xs">
        <span className="text-xs text-ink-3">{name} の年間予算（万円）</span>
        <input
          inputMode="numeric"
          value={v}
          onChange={(e) => setV(e.target.value)}
          className="num mt-1 h-9 w-full rounded-lg border border-line-2 bg-panel px-3 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
        />
        {!valid && <span className="mt-1 block text-xs text-fail-ink">1 万円以上の数で入れてください</span>}
      </label>
    </MasterEditor>
  );
}
