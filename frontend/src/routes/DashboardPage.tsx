import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronRight, Clock3, FileSearch, Inbox, MailQuestion, PenLine, Stamp } from "lucide-react";
import { useCrumbs } from "@/components/shell/crumbs";
import { Meter } from "@/components/ui/Meter";
import { Panel } from "@/components/ui/Panel";
import { EmptyState, ErrorState, RowsSkeleton, Skeleton } from "@/components/ui/States";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { useAuth } from "@/lib/auth";
import { cx } from "@/lib/cx";
import { formatDateLong, formatNumber, formatPercent } from "@/lib/format";
import { q } from "@/lib/queries";
import { useToday } from "@/lib/today";
import { CaseNo, DueDate, isOpen } from "./cases/common";
import { NextChip, nextStep } from "./cases/next";
import { formatAgo } from "@/components/shell/Notifications";
import { DecisionsPanel, KpiPanel, RequestsPanel } from "./home/RolePanels";
import { TodayPanel } from "./home/TodayPanel";
import { UnroutedMailPanel } from "./home/UnroutedMailPanel";
import { ProblemsPanel, systemQuery } from "./admin/SystemPage";

const STAGES = [
  { status: "received", label: "受付", icon: Inbox },
  { status: "collecting", label: "見積回収中", icon: Clock3 },
  { status: "comparing", label: "比較・選定", icon: FileSearch },
  { status: "inquiring", label: "照会中", icon: MailQuestion },
  { status: "drafting", label: "申請書作成", icon: PenLine },
  { status: "pending_approval", label: "承認待ち", icon: Stamp },
] as const;

const HEADING: Record<string, (name: string) => string> = {
  buyer: (n) => `${n}さんの案件`,
  approver: (n) => `${n}さんの決裁`,
  requester: (n) => `${n}さんの依頼`,
  admin: () => "全体の状況",
};

/** ホーム：ロールごとに、いま見るべきものを上から（docs/m6_operations.md §4）。 */
export function DashboardPage() {
  useCrumbs(["ホーム"], "home");
  const { user } = useAuth();
  const today = useToday();
  const role = user?.role ?? "buyer";
  const kpi = role === "admin" || (role === "approver" && user?.department_code === "D-PU");

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 pt-1">
        <h1 className="text-xl font-semibold tracking-[-0.01em] text-ink">{user ? (HEADING[role] ?? HEADING.buyer!)(user.name.split(" ")[0]!) : "ホーム"}</h1>
        <span className="num text-sm text-ink-3">{formatDateLong(today)}</span>
      </header>

      {role === "requester" ? (
        <div className="max-w-4xl">
          <RequestsPanel />
        </div>
      ) : (
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
          <div className="min-w-0 space-y-5">
            {role === "admin" && <AdminSystemSummary />}
            {role === "buyer" && <TodayPanel />}
            {role === "approver" && <ApprovalInbox />}
            {role !== "approver" && <CasesPanel />}
            {role === "buyer" && <UnroutedMailPanel />}
            {role === "approver" && <DecisionsPanel />}
          </div>
          <div className="space-y-5">
            {kpi && <KpiPanel />}
            <BudgetsPanel />
            {role !== "approver" && <FlaggedSuppliersPanel />}
          </div>
        </div>
      )}
    </div>
  );
}

/** 管理者：システムの確かめてほしいこと（なければ 1 行）。 */
function AdminSystemSummary() {
  const s = useQuery(systemQuery);
  if (!s.data) return null;
  return <ProblemsPanel s={s.data} compact />;
}

/** 進行中の案件（購買担当は自分の担当、管理者は全件）。工程ごとの件数と、次にやること。 */
function CasesPanel() {
  const { user } = useAuth();
  const today = useToday();
  const cases = useQuery(q.cases());
  const overview = useQuery(q.overview());
  const byNo = new Map((overview.data ?? []).map((o) => [o.case_no, o]));
  const open = (cases.data ?? []).filter((c) => isOpen(c.status));
  const mine = user?.role === "buyer" ? open.filter((c) => c.buyer?.id === user.id) : open;
  const count = (status: string) => mine.filter((c) => c.status === status).length;
  return (
      <Panel
        title={user?.role === "buyer" ? "担当の案件" : "進行中の案件"}
        action={<Link to="/cases" className="text-xs font-medium text-accent-ink hover:underline">すべて見る</Link>}
        flush
      >
        {/* 工程ごとの件数：数の大きさではなく、どこに案件が溜まっているかを 1 行で */}
        <ol aria-label="工程ごとの件数" className="flex flex-wrap gap-x-1 gap-y-1.5 px-5 pb-3">
          {STAGES.map((st) => {
            const n = count(st.status);
            return (
              <li
                key={st.status}
                className={cx(
                  "inline-flex h-7 items-center gap-1.5 rounded-full px-2.5 text-xs",
                  n > 0 ? "bg-accent-soft font-medium text-accent-ink" : "text-ink-3",
                )}
              >
                <st.icon className="size-3.5 shrink-0" aria-hidden />
                {st.label}
                <span className="num">{n}</span>
              </li>
            );
          })}
        </ol>
        {cases.isPending ? (
          <RowsSkeleton rows={4} />
        ) : cases.isError ? (
          <ErrorState error={cases.error} onRetry={() => cases.refetch()} />
        ) : mine.length === 0 ? (
          <EmptyState title="進行中の案件はありません" />
        ) : (
          <ul className="appear">
            {mine.map((c) => {
              const o = byNo.get(c.case_no);
              return (
                <li key={c.case_no} className="border-t border-line first:border-t-0">
                  <Link
                    to="/cases/$caseNo"
                    params={{ caseNo: c.case_no }}
                    className="group grid grid-cols-[minmax(0,1fr)_auto] gap-x-5 gap-y-1.5 px-5 py-3.5 transition-colors duration-150 hover:bg-panel-2 md:grid-cols-[minmax(0,1fr)_17rem_6.5rem_1rem] md:items-center"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 text-xs text-ink-3">
                        <CaseNo value={c.case_no} />
                        <span className="truncate">{c.department_name}</span>
                      </div>
                      <div className="mt-0.5 truncate font-medium text-ink">{c.title}</div>
                    </div>
                    <div className="col-start-2 row-start-1 text-right md:col-start-3">
                      <DueDate today={today} date={c.desired_date} status={c.status} />
                    </div>
                    <div className="col-span-2 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 md:col-span-1 md:col-start-2 md:row-start-1 md:block">
                      <NextChip step={nextStep(c, o)} />
                      {o?.recommended_supplier && !o.hold && (
                        <div className="flex min-w-0 items-baseline gap-1.5 text-xs md:mt-1">
                          <span className="min-w-0 truncate text-ink-2">{o.recommended_supplier}</span>
                          {o.recommended_total !== null && <span className="num shrink-0 text-ink-3">{formatNumber(o.recommended_total)}円</span>}
                        </div>
                      )}
                    </div>
                    <ChevronRight
                      className="hidden size-4 text-ink-3 transition-transform duration-150 group-hover:translate-x-0.5 md:col-start-4 md:row-start-1 md:block"
                      aria-hidden
                    />
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
  );
}

function BudgetsPanel() {
  const budgets = useQuery(q.budgets());
  return (
    <Panel title="予算の消化" action={<Link to="/budgets" className="text-xs font-medium text-accent-ink hover:underline">予算へ</Link>}>
      {budgets.isPending ? (
        <div className="space-y-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-8" />
          ))}
        </div>
      ) : budgets.isError ? (
        <ErrorState error={budgets.error} />
      ) : (
        <ul className="appear space-y-4">
          {[...budgets.data]
            .sort((a, b) => b.rate - a.rate)
            .slice(0, 5)
            .map((b) => (
              <li key={b.name}>
                <div className="mb-1.5 flex items-baseline justify-between text-sm">
                  <span className="text-ink">{b.name}</span>
                  <span className="num text-xs text-ink-3">
                    <b className="font-semibold text-ink">{formatPercent(b.rate)}</b>・残り {formatNumber(Math.round((b.annual_amount - b.executed_amount) / 10_000))}万円
                  </span>
                </div>
                <Meter value={b.rate} label={`${b.name}の消化率`} tone="accent" />
              </li>
            ))}
        </ul>
      )}
    </Panel>
  );
}

function FlaggedSuppliersPanel() {
  const suppliers = useQuery(q.suppliers());
  const flagged = (suppliers.data ?? []).filter((s) => s.status === "suspended" || !s.evaluation?.meets_threshold);
  return (
    <Panel title="選定できない仕入先" flush>
      {suppliers.isPending ? (
        <RowsSkeleton rows={3} />
      ) : (
        <ul className="appear">
          {flagged.map((s) => (
            <li key={s.code} className="border-t border-line first:border-t-0">
              <Link to="/suppliers/$code" params={{ code: s.code }} className="flex items-center gap-3 px-5 py-3 transition-colors duration-150 hover:bg-panel-2">
                <VerdictGlyph verdict="fail" size={15} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-ink">{s.name}</div>
                  <div className="num text-xs text-ink-3">
                    {s.status === "suspended" ? "取引停止中" : `納期遵守率 ${s.evaluation?.on_time_rate ?? "—"}%（基準 85%）`}
                  </div>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/** 決裁者：自分の番の承認待ち。スマホで開いてすぐ押せるように、行全体を大きな押し場所にする。 */
function ApprovalInbox() {
  const items = useQuery(q.approvals());
  if (items.isPending) return <Skeleton className="h-24 rounded-xl" />;
  if (items.isError) return <ErrorState error={items.error} onRetry={() => items.refetch()} />;
  return (
    <Panel title="あなたの承認待ち" meta={items.data.length ? `${items.data.length} 件` : undefined} flush>
      {items.data.length === 0 ? (
        <p className="px-5 pb-4 text-sm text-ink-3">いま承認を待っている申請はありません。</p>
      ) : (
        <ul className="appear">
          {items.data.map((a) => (
            <li key={a.case_no} className="border-t border-line first:border-t-0">
              <Link
                to="/cases/$caseNo/application"
                params={{ caseNo: a.case_no }}
                className="group flex items-center gap-4 px-5 py-3.5 transition-colors duration-150 hover:bg-panel-2"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-xs text-ink-3">
                    <CaseNo value={a.case_no} />
                    {a.buyer_name && <span>担当 {a.buyer_name}</span>}
                  </div>
                  <div className="mt-0.5 truncate font-medium text-ink">{a.title}</div>
                  <div className="num mt-0.5 text-xs text-ink-2">
                    {a.supplier_name}
                    {a.amount != null && `・${formatNumber(a.amount)}円`}
                    {a.submitted_at && <span className="whitespace-nowrap text-ink-3">・提出 {formatAgo(a.submitted_at)}</span>}
                  </div>
                </div>
                <span className="inline-flex h-8 shrink-0 items-center rounded-lg bg-accent px-3 text-sm font-medium text-on-accent">開いて決裁</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
