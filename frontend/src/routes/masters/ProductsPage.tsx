import { useQuery } from "@tanstack/react-query";
import { PenLine } from "lucide-react";
import { Fragment, useState } from "react";
import type { Schemas } from "@/api/client";
import { useCrumbs } from "@/components/shell/crumbs";
import { PageTitle, Panel } from "@/components/ui/Panel";
import { ErrorState, RowsSkeleton } from "@/components/ui/States";
import { useAuth } from "@/lib/auth";
import { formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";
import { MasterEditor, MasterHistory, SavedNote } from "./MasterEditor";

type Product = Schemas["ProductOut"];

/** 品目・品類（標準単価は第 14 条の価格の妥当性に使う）。管理者は標準単価を直せる。 */
export function ProductsPage() {
  useCrumbs(["品目"], "products");
  const products = useQuery(q.products());
  const cats = useQuery(q.categories());
  const { user } = useAuth();
  const admin = user?.role === "admin";
  const [editing, setEditing] = useState<string | null>(null);
  const [saved, setSaved] = useState<Schemas["MasterPreviewOut"] | null>(null);
  const byCat = new Map<string, Product[]>();
  for (const p of products.data ?? []) byCat.set(p.category_code, [...(byCat.get(p.category_code) ?? []), p]);

  return (
    <div className="space-y-5">
      <PageTitle title="品目" meta="標準単価は、見積単価が 120% を超えていないかの判定（第14条）に使います" />
      {saved && <SavedNote p={saved} onClose={() => setSaved(null)} />}
      <div className="overflow-x-auto rounded-xl bg-panel shadow-card">
        {products.isPending || cats.isPending ? (
          <RowsSkeleton rows={8} />
        ) : products.isError ? (
          <ErrorState error={products.error} onRetry={() => products.refetch()} />
        ) : (
          <table className="w-full text-sm sm:min-w-[620px]">
            <thead>
              <tr className="text-left text-xs text-ink-3">
                <th className="px-5 py-3 font-medium">品目</th>
                <th className="hidden px-4 py-3 font-medium sm:table-cell">単位</th>
                <th className="px-4 py-3 text-right font-medium">標準単価</th>
                {admin && <th className="w-40 px-5 py-3"><span className="sr-only">操作</span></th>}
              </tr>
            </thead>
            {(cats.data ?? []).map((c) => (
              <tbody key={c.code}>
                <tr className="border-t border-line bg-panel-2">
                  <th colSpan={admin ? 4 : 3} className="px-5 py-2 text-left text-xs font-medium text-ink-2">
                    {c.name}
                    <span className="ml-2 font-normal text-ink-3">予算科目：{c.budget_account}</span>
                  </th>
                </tr>
                {(byCat.get(c.code) ?? []).map((p) => (
                  <Fragment key={p.code}>
                    <tr className="border-t border-line">
                      <td className="px-5 py-3">
                        <span className="text-ink">{p.name}</span>
                        <span className="ml-2 font-mono text-xs whitespace-nowrap text-ink-3">
                          {p.code}
                          <span className="sm:hidden">・{p.unit}</span>
                        </span>
                      </td>
                      <td className="hidden px-4 py-3 text-ink-2 sm:table-cell">{p.unit}</td>
                      <td className="num px-4 py-3 text-right whitespace-nowrap text-ink">{p.standard_unit_price != null ? `${formatNumber(p.standard_unit_price)}円` : <span className="text-ink-3">なし</span>}</td>
                      {admin && (
                        <td className="px-5 py-3 text-right">
                          {editing !== p.code && (
                            <button type="button" onClick={() => { setSaved(null); setEditing(p.code); }} className="press inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium whitespace-nowrap text-accent-ink hover:bg-accent-soft">
                              <PenLine className="size-3.5" aria-hidden />
                              <span className="hidden sm:inline">標準単価を</span>直す
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                    {editing === p.code && (
                      <tr>
                        <td colSpan={4} className="border-t border-line bg-panel-2/60 px-5 py-4">
                          <PriceForm p={p} onCancel={() => setEditing(null)} onSaved={(r) => { setEditing(null); setSaved(r); }} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            ))}
          </table>
        )}
      </div>
      {admin && (
        <Panel title="変更の記録">
          <MasterHistory kind="product" />
          <p className="text-xs text-ink-3 only:block [&:not(:only-child)]:hidden">まだ変更はありません。</p>
        </Panel>
      )}
    </div>
  );
}

function PriceForm({ p, onCancel, onSaved }: { p: Product; onCancel: () => void; onSaved: (r: Schemas["MasterPreviewOut"]) => void }) {
  const [v, setV] = useState(p.standard_unit_price != null ? String(p.standard_unit_price) : "");
  const n = v.trim() === "" ? null : Number(v.replace(/[,，]/g, ""));
  const valid = n === null || (Number.isInteger(n) && n > 0);
  const changes: Record<string, unknown> = valid && n !== p.standard_unit_price ? { standard_unit_price: n } : {};
  return (
    <MasterEditor kind="product" itemKey={p.code} changes={changes} onCancel={onCancel} onSaved={onSaved}>
      <label className="block max-w-xs">
        <span className="text-xs text-ink-3">{p.name} の標準単価（円・空にすると「なし」）</span>
        <input
          inputMode="numeric"
          value={v}
          onChange={(e) => setV(e.target.value)}
          className="num mt-1 h-9 w-full rounded-lg border border-line-2 bg-panel px-3 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
        />
        {!valid && <span className="mt-1 block text-xs text-fail-ink">1 円以上の整数で入れてください</span>}
      </label>
    </MasterEditor>
  );
}
