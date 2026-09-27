import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { useCrumbs } from "@/components/shell/crumbs";
import { Tag } from "@/components/ui/Badge";
import { MonthlyOrdersChart } from "@/components/ui/MonthlyOrdersChart";
import { Fields, Panel } from "@/components/ui/Panel";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateLong, formatDateShort, formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";
import { ON_TIME_THRESHOLD, Selectable } from "./SuppliersPage";

/** メールアドレスは @ と . の後ろでだけ折り返す */
function breakAtDots(email: string) {
  return email.split(/(?<=[@.])/).map((part, i) => (
    <span key={i}>
      {part}
      <wbr />
    </span>
  ));
}

export function SupplierDetailPage() {
  const { code } = useParams({ from: "/app/suppliers/$code" });
  const s = useQuery(q.supplier(code));
  useCrumbs([<Link key="l" to="/suppliers" className="hover:text-ink">仕入先</Link>, s.data?.name ?? code], `${code}-${s.data ? 1 : 0}`);

  if (s.isPending) return <Skeleton className="h-72 w-full rounded-xl" />;
  if (s.isError) return <ErrorState error={s.error} onRetry={() => s.refetch()} />;
  const d = s.data;
  const ev = d.evaluation;

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-xl font-semibold tracking-[-0.01em] text-ink sm:text-2xl">{d.name}</h1>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <span className="font-mono text-xs text-ink-3">{d.code}</span>
          <Selectable s={d} />
          {d.name_en && <span>{d.name_en}</span>}
          {d.categories.map((c) => (
            <Tag key={c.code}>{c.name}</Tag>
          ))}
        </div>
      </header>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[340px_minmax(0,1fr)]">
        <div className="space-y-5">
          <Panel title="仕入先評価">
            <ul className="space-y-3">
              <li className="flex gap-2.5 text-sm">
                <VerdictGlyph verdict={d.status === "suspended" ? "fail" : "pass"} size={16} className="mt-[3px]" />
                <span>
                  <span className="font-medium text-ink">取引状態</span>
                  <span className={cx("block", d.status === "suspended" ? "text-fail-ink" : "text-ink-2")}>
                    {d.status === "suspended" ? `取引停止中（${d.suspended_since ? formatDateLong(d.suspended_since) : ""}から）。見積依頼も発注もできません` : "取引中"}
                  </span>
                </span>
              </li>
              {ev && (
                <li className="flex gap-2.5 text-sm">
                  <VerdictGlyph verdict={ev.meets_threshold ? "pass" : "fail"} size={16} className="mt-[3px]" />
                  <span>
                    <span className="font-medium text-ink">
                      納期遵守率 <span className="num">{ev.on_time_rate}%</span>・評価 {ev.rank}
                    </span>
                    <span className={cx("block", ev.meets_threshold ? "text-ink-2" : "text-fail-ink")}>
                      {ev.meets_threshold
                        ? `基準（${ON_TIME_THRESHOLD}% 以上・評価 D 以外）を満たしています`
                        : `基準の ${ON_TIME_THRESHOLD}% を下回るため、原則として選定しません`}
                    </span>
                    <span className="num mt-1 block text-xs text-ink-3">
                      約束日を過ぎた {ev.orders_count} 件のうち {ev.on_time_count} 件が期限内・{formatDateLong(ev.as_of)} 締め
                    </span>
                  </span>
                </li>
              )}
            </ul>
          </Panel>
          <Panel title="連絡先">
            <Fields
              items={[
                ["担当者", d.contact_name],
                ["メール", <span key="m">{breakAtDots(d.contact_email)}</span>],
                ...(d.suspended_since ? ([["取引停止日", formatDateLong(d.suspended_since)]] as [string, string][]) : []),
              ]}
            />
          </Panel>
        </div>
        <div className="space-y-5">
          <Panel title="月別の発注" meta="直近 12 か月">
            <MonthlyOrdersChart data={d.monthly} />
          </Panel>
          <Panel title="最近の発注" flush>
            {/* スマホ：遅延の記録が画面外に隠れないよう縦に並べる */}
            <ul className="sm:hidden">
              {d.recent_orders.map((o) => {
                const late = o.delivered_on ? o.delivered_on > o.promised_on : false;
                return (
                  <li key={o.po_no} className="border-t border-line px-5 py-3 first:border-t-0">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="min-w-0 text-sm text-ink">{o.product_name}</span>
                      <span className="num shrink-0 text-sm whitespace-nowrap text-ink">{formatNumber(o.amount)}円</span>
                    </div>
                    <div className="num mt-1 flex flex-wrap items-center gap-x-2 text-xs text-ink-3">
                      <span className="font-mono whitespace-nowrap">{o.po_no}</span>
                      <span className="whitespace-nowrap">
                        約束 {formatDateShort(o.promised_on)} → 着荷{" "}
                        {o.delivered_on ? (
                          <span className={cx("inline-flex items-center gap-1", late ? "font-medium text-fail-ink" : "text-ink-2")}>
                            {late && <VerdictGlyph verdict="fail" size={12} />}
                            {formatDateShort(o.delivered_on)}
                          </span>
                        ) : (
                          "未着"
                        )}
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
            <div className="hidden overflow-x-auto sm:block">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="text-left text-xs text-ink-3">
                  <th className="px-5 py-2.5 font-medium">発注番号</th>
                  <th className="px-4 py-2.5 font-medium">品目</th>
                  <th className="px-4 py-2.5 text-right font-medium">金額</th>
                  <th className="px-5 py-2.5 font-medium">約束日 → 着荷</th>
                </tr>
              </thead>
              <tbody>
                {d.recent_orders.map((o) => {
                  const late = o.delivered_on ? o.delivered_on > o.promised_on : false;
                  return (
                    <tr key={o.po_no} className="border-t border-line">
                      <td className="px-5 py-3 font-mono text-xs whitespace-nowrap text-ink-3">{o.po_no}</td>
                      <td className="px-4 py-3">
                        <div className="text-ink">{o.product_name}</div>
                        <div className="num text-xs text-ink-3">
                          {o.quantity.toLocaleString()} × {formatNumber(o.unit_price)}円・{formatDateShort(o.ordered_on)} 発注
                        </div>
                      </td>
                      <td className="num px-4 py-3 text-right whitespace-nowrap text-ink">{formatNumber(o.amount)}円</td>
                      <td className="num px-5 py-3">
                        <span className="text-ink-2">{formatDateShort(o.promised_on)}</span>
                        <span className="mx-1.5 text-ink-3">→</span>
                        {o.delivered_on ? (
                          <span className={cx("inline-flex items-center gap-1", late ? "font-medium text-fail-ink" : "text-ink")}>
                            {late && <VerdictGlyph verdict="fail" size={12} />}
                            {formatDateShort(o.delivered_on)}
                          </span>
                        ) : (
                          <span className="text-ink-3">未着</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
}
