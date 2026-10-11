import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronRight } from "lucide-react";
import { Panel } from "@/components/ui/Panel";
import { EmptyState, ErrorState, RowsSkeleton, Skeleton } from "@/components/ui/States";
import { cx } from "@/lib/cx";
import { formatDateShort, formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";
import { formatAgo } from "@/components/shell/Notifications";
import { CaseNo } from "../cases/common";

const STEPS = ["見積依頼", "比較・選定", "申請書", "決裁"];

/** 4 段の進み具合（いまの段まで塗る）。承認済みは全部塗る。 */
function Progress({ stage, done }: { stage: number; done: boolean }) {
  return (
    <div className="flex items-center gap-1" role="img" aria-label={done ? "承認済み" : `${STEPS[stage - 1]}の段階`}>
      {STEPS.map((s, i) => (
        <span
          key={s}
          className={cx(
            "h-1.5 w-full max-w-12 rounded-full",
            done || i + 1 < stage ? "bg-accent" : i + 1 === stage ? "bg-accent/45" : "bg-line-2",
          )}
        />
      ))}
    </div>
  );
}

/** 依頼者：自部門の依頼が、いまどこで何を待っているか。 */
export function RequestsPanel() {
  const rows = useQuery(q.homeRequests());
  return (
    <Panel title="依頼の進み具合" meta="進行中と、直近 30 日に承認されたもの" flush>
      {rows.isPending ? (
        <RowsSkeleton rows={3} />
      ) : rows.isError ? (
        <ErrorState error={rows.error} onRetry={() => rows.refetch()} />
      ) : rows.data.length === 0 ? (
        <EmptyState title="進行中の依頼はありません" />
      ) : (
        <ul className="appear">
          {rows.data.map((r) => {
            const done = r.status === "approved";
            return (
              <li key={r.case_no} className="border-t border-line first:border-t-0">
                <Link
                  to="/cases/$caseNo"
                  params={{ caseNo: r.case_no }}
                  className="group grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-5 py-3.5 transition-colors duration-150 hover:bg-panel-2 md:grid-cols-[minmax(0,1fr)_14rem_auto]"
                >
                  <div className="min-w-0">
                    <CaseNo value={r.case_no} className="text-xs text-ink-3" />
                    <div className="truncate font-medium text-ink">{r.title}</div>
                    <div className={cx("mt-0.5 text-xs", done ? "text-pass-ink" : "text-ink-2")}>
                      {done && r.approved_on ? `承認されました（${formatDateShort(r.approved_on)}）` : r.waiting_for}
                    </div>
                  </div>
                  <div className="col-span-2 row-start-2 md:col-span-1 md:col-start-2 md:row-start-1">
                    <Progress stage={r.stage} done={done} />
                    <div className="mt-1 text-2xs text-ink-3">{done ? "承認済み" : STEPS[r.stage - 1]}・希望納期 {formatDateShort(r.desired_date)}</div>
                  </div>
                  <ChevronRight className="col-start-2 row-start-1 size-4 text-ink-3 transition-transform duration-150 group-hover:translate-x-0.5 md:col-start-3" aria-hidden />
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

const TIER = { T1: "課長", T2: "部長", T3: "本部長", T4: "取締役" } as Record<string, string>;

/** 決裁者：自分が最近した決裁。 */
export function DecisionsPanel() {
  const rows = useQuery(q.homeDecisions());
  if (rows.isPending) return <Skeleton className="h-40 rounded-xl" />;
  if (rows.isError || !rows.data.length) return null;
  return (
    <Panel title="最近の決裁" flush>
      <ul className="appear">
        {rows.data.map((d, i) => (
          <li key={`${d.case_no}-${i}`} className="border-t border-line first:border-t-0">
            <Link to="/cases/$caseNo" params={{ caseNo: d.case_no }} className="flex items-center gap-3 px-5 py-3 transition-colors duration-150 hover:bg-panel-2">
              <span
                className={cx(
                  "inline-flex h-6 shrink-0 items-center rounded-full px-2 text-2xs font-medium",
                  d.result === "approved" ? "bg-pass-soft text-pass-ink" : "bg-warn-soft text-warn-ink",
                )}
              >
                {d.result === "approved" ? "承認" : "差し戻し"}
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm text-ink">{d.title}</div>
                <div className="num truncate text-xs text-ink-3">
                  {TIER[d.tier] ?? d.tier}として・{formatAgo(d.at)}
                  {d.amount != null && `・${formatNumber(d.amount)}円`}
                </div>
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function delta(now: number | null | undefined, prev: number | null | undefined, unit: string, better: "up" | "down") {
  if (now == null || prev == null) return null;
  const d = now - prev;
  if (Math.abs(d) < 1e-9) return <span className="text-ink-3">前の 30 日と同じ</span>;
  const good = better === "up" ? d > 0 : d < 0;
  return (
    <span className={good ? "text-pass-ink" : "text-ink-3"}>
      前の 30 日より {d > 0 ? "+" : "−"}
      {formatNumber(Math.abs(Math.round(d * 10) / 10))}
      {unit}
    </span>
  );
}

/** 購買課長・管理者：購買課の状況（直近 30 日）。数字は大きく見せず、比べられる形で並べる。 */
export function KpiPanel() {
  const k = useQuery(q.homeKpi());
  if (k.isPending) return <Skeleton className="h-48 rounded-xl" />;
  if (k.isError) return null;
  const v = k.data;
  const prev = v.prev as Record<string, number | null>;
  const rows: { label: string; value: string; sub: React.ReactNode }[] = [
    {
      label: "承認",
      value: `${v.approved} 件・${formatNumber(Math.round(v.approved_amount / 10_000))}万円`,
      sub: delta(v.approved, prev.approved, " 件", "up"),
    },
    {
      label: "受付から承認まで",
      value: v.lead_days_median != null ? `中央値 ${v.lead_days_median} 日` : "—",
      sub: delta(v.lead_days_median, prev.lead_days_median, " 日", "down"),
    },
    {
      label: "差し戻し",
      value: v.returned_rate != null ? `提出の ${Math.round(v.returned_rate * 100)}%` : "—",
      sub: delta(v.returned_rate != null ? v.returned_rate * 100 : null, prev.returned_rate != null ? prev.returned_rate * 100 : null, " ポイント", "down"),
    },
    {
      label: "規程で止めた見積",
      value: `${v.stopped_quotes} 件`,
      sub: (
        <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-ink-2">
          {Object.entries(v.stopped_by).map(([why, n]) => (
            <span key={why} className="whitespace-nowrap">
              {why} {n}
            </span>
          ))}
        </span>
      ),
    },
  ];
  return (
    <Panel title="購買課の状況" meta={`直近 ${v.days} 日`}>
      <dl className="appear divide-y divide-line">
        {rows.map((r) => (
          <div key={r.label} className="grid grid-cols-[8.5rem_minmax(0,1fr)] gap-x-4 py-2.5 first:pt-0 last:pb-0">
            <dt className="text-sm text-ink-2">{r.label}</dt>
            <dd>
              <div className="num text-sm font-semibold text-ink">{r.value}</div>
              {r.sub && <div className="num mt-0.5 text-xs">{r.sub}</div>}
            </dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}
