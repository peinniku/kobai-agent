import { useQuery } from "@tanstack/react-query";
import { PenLine } from "lucide-react";
import { useState } from "react";
import type { Schemas } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Segmented } from "@/components/ui/Segmented";
import { useAuth } from "@/lib/auth";
import { MasterEditor, MasterHistory, SavedNote } from "./MasterEditor";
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
  const { user } = useAuth();
  const admin = user?.role === "admin";
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState<Schemas["MasterPreviewOut"] | null>(null);
  useCrumbs([<Link key="l" to="/suppliers" className="hover:text-ink">仕入先</Link>, s.data?.name ?? code], `${code}-${s.data ? 1 : 0}`);

  if (s.isPending) return <Skeleton className="h-72 w-full rounded-xl" />;
  if (s.isError) return <ErrorState error={s.error} onRetry={() => s.refetch()} />;
  const d = s.data;
  const ev = d.evaluation;

  return (
    <div className="space-y-5">
      <header>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h1 className="text-xl font-semibold tracking-[-0.01em] text-ink sm:text-2xl">{d.name}</h1>
          {admin && !editing && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setSaved(null);
                setEditing(true);
              }}
            >
              <PenLine className="size-3.5" />
              取引状態・連絡先を直す
            </Button>
          )}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <span className="font-mono text-xs text-ink-3">{d.code}</span>
          <Selectable s={d} />
          {d.name_en && <span>{d.name_en}</span>}
          {d.categories.map((c) => (
            <Tag key={c.code}>{c.name}</Tag>
          ))}
        </div>
      </header>

      {saved && <SavedNote p={saved} onClose={() => setSaved(null)} />}
      {editing && (
        <Panel title="仕入先を直す" meta="保存の前に、進行中の案件の判定への影響を見せます">
          <SupplierForm
            d={d}
            onCancel={() => setEditing(false)}
            onSaved={(p) => {
              setEditing(false);
              setSaved(p);
            }}
          />
        </Panel>
      )}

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
          {admin && (
            <Panel title="変更の記録">
              <MasterHistory kind="supplier" itemKey={d.code} />
              <p className="text-xs text-ink-3 only:block [&:not(:only-child)]:hidden">まだ変更はありません。</p>
            </Panel>
          )}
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

type Detail = Schemas["SupplierDetailOut"];

const input =
  "mt-1 h-9 w-full rounded-lg border border-line-2 bg-panel px-3 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line";

function SupplierForm({ d, onCancel, onSaved }: { d: Detail; onCancel: () => void; onSaved: (p: Schemas["MasterPreviewOut"]) => void }) {
  const cats = useQuery(q.categories());
  const [status, setStatus] = useState<"active" | "suspended">(d.status as "active" | "suspended");
  const [name, setName] = useState(d.contact_name);
  const [email, setEmail] = useState(d.contact_email);
  const [codes, setCodes] = useState<string[]>(d.categories.map((c) => c.code));
  const changes: Record<string, unknown> = {};
  if (status !== d.status) changes.status = status;
  if (name.trim() !== d.contact_name) changes.contact_name = name;
  if (email.trim() !== d.contact_email) changes.contact_email = email;
  if ([...codes].sort().join() !== d.categories.map((c) => c.code).sort().join()) changes.categories = codes;

  return (
    <MasterEditor kind="supplier" itemKey={d.code} changes={changes} onCancel={onCancel} onSaved={onSaved}>
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <span className="text-xs text-ink-3">取引状態</span>
          <div className="mt-1">
            <Segmented
              label="取引状態"
              value={status}
              onChange={setStatus}
              options={[
                { value: "active", label: "取引中" },
                { value: "suspended", label: "停止" },
              ]}
            />
          </div>
          {status === "suspended" && d.status !== "suspended" && <p className="mt-1.5 text-xs text-warn-ink">停止すると、見積依頼も発注もできなくなります（停止日は今日）。</p>}
        </div>
        <div>
          <span className="text-xs text-ink-3">取扱品類</span>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {(cats.data ?? []).map((c) => {
              const on = codes.includes(c.code);
              return (
                <label key={c.code} className={cx("inline-flex cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 text-sm ring-1 transition-colors duration-150", on ? "bg-accent-soft text-accent-ink ring-accent-line" : "text-ink-2 ring-line hover:bg-panel-2")}>
                  <input type="checkbox" className="sr-only" checked={on} onChange={() => setCodes((x) => (on ? x.filter((y) => y !== c.code) : [...x, c.code]))} />
                  {c.name}
                </label>
              );
            })}
          </div>
        </div>
        <label className="block">
          <span className="text-xs text-ink-3">担当者</span>
          <input value={name} onChange={(e) => setName(e.target.value)} className={input} />
        </label>
        <label className="block">
          <span className="text-xs text-ink-3">メール（*.example.jp）</span>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} className={input} />
        </label>
      </div>
    </MasterEditor>
  );
}
