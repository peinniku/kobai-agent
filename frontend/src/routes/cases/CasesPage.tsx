import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Search } from "lucide-react";
import { useDeferredValue, useState } from "react";
import type { Schemas } from "@/api/client";
import { useCrumbs } from "@/components/shell/crumbs";
import { StatusBadge } from "@/components/ui/Badge";
import { PageTitle } from "@/components/ui/Panel";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, ErrorState, RowsSkeleton } from "@/components/ui/States";
import { formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";
import { useToday } from "@/lib/today";
import { CaseNo, DueDate, isOpen } from "./common";
import { NextChip, nextStep } from "./next";

type Tab = "open" | "closed" | "all";
const inTab = (tab: Tab, status: string) => (tab === "all" ? true : tab === "open" ? isOpen(status) : !isOpen(status));

type Overview = Schemas["CaseOverviewOut"];
type Summary = Schemas["CaseSummaryOut"];

/** 次にやることと、推薦があればその仕入先と金額 */
export function Judgement({ c, o }: { c: Summary; o?: Overview }) {
  return (
    <span className="flex flex-col items-start gap-1">
      <NextChip step={nextStep(c, o)} />
      {o?.recommended_supplier && !o.hold && (
        <span className="text-xs text-ink-2">
          {o.recommended_supplier}
          {o.recommended_total !== null && <span className="num ml-1.5 whitespace-nowrap text-ink-3">{formatNumber(o.recommended_total)}円</span>}
        </span>
      )}
    </span>
  );
}

export function CasesPage() {
  useCrumbs(["案件"], "cases");
  const today = useToday();
  const [tab, setTab] = useState<Tab>("open");
  const [text, setText] = useState("");
  const search = useDeferredValue(text.trim());
  const cases = useQuery(q.cases(search ? { q: search } : {}));
  const overview = useQuery(q.overview());
  const byNo = new Map((overview.data ?? []).map((o) => [o.case_no, o]));
  const all = cases.data ?? [];
  const rows = all.filter((c) => inTab(tab, c.status));
  const count = (t: Tab) => all.filter((c) => inTab(t, c.status)).length;

  return (
    <>
      <PageTitle title="案件" />
      <div className="rounded-xl bg-panel shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
          <Segmented
            label="表示する案件"
            value={tab}
            onChange={setTab}
            options={[
              { value: "open", label: `進行中 ${cases.data ? count("open") : ""}` },
              { value: "closed", label: `完了 ${cases.data ? count("closed") : ""}` },
              { value: "all", label: `すべて ${cases.data ? count("all") : ""}` },
            ]}
          />
          <label className="relative w-full sm:w-72">
            <span className="sr-only">案件番号・件名で探す</span>
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-3" />
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="案件番号・件名で探す"
              className="h-9 w-full rounded-lg border border-line-2 bg-panel pr-3 pl-9 text-sm placeholder:text-ink-3 focus:border-ink-3"
            />
          </label>
        </div>

        {cases.isPending ? (
          <RowsSkeleton />
        ) : cases.isError ? (
          <ErrorState error={cases.error} onRetry={() => cases.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState title={search ? `「${search}」に当てはまる案件はありません` : "この区分の案件はありません"} />
        ) : (
          <>
            <table className="hidden w-full text-sm md:table">
              <thead>
                <tr className="text-left text-xs text-ink-3">
                  <th className="px-5 py-3 font-medium">案件</th>
                  <th className="px-4 py-3 font-medium">依頼部門</th>
                  <th className="px-4 py-3 font-medium">希望納期</th>
                  <th className="px-4 py-3 font-medium">次にやること</th>
                  <th className="px-5 py-3 font-medium">状態</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.case_no} className="group relative border-t border-line transition-colors duration-150 hover:bg-panel-2">
                    <td className="max-w-[26rem] px-5 py-3.5">
                      <Link to="/cases/$caseNo" params={{ caseNo: c.case_no }} className="font-medium text-ink after:absolute after:inset-0">
                        {c.title}
                      </Link>
                      <div className="mt-0.5 flex items-center gap-2 text-xs text-ink-3">
                        <CaseNo value={c.case_no} />
                        <span className="num">
                          {c.quantity.toLocaleString()} {c.unit}・予算 {formatNumber(c.budget_amount)}円
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-ink-2">{c.department_name}</td>
                    <td className="px-4 py-3.5">
                      <DueDate today={today} date={c.desired_date} status={c.status} />
                    </td>
                    <td className="px-4 py-3.5">
                      <Judgement c={c} o={byNo.get(c.case_no)} />
                    </td>
                    <td className="px-5 py-3.5">
                      <StatusBadge status={c.status} label={c.status_label} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className="md:hidden">
              {rows.map((c) => (
                <li key={c.case_no} className="border-t border-line first:border-t-0">
                  <Link to="/cases/$caseNo" params={{ caseNo: c.case_no }} className="block px-4 py-3.5 active:bg-panel-2">
                    <div className="flex items-center justify-between gap-2">
                      <CaseNo value={c.case_no} />
                      <StatusBadge status={c.status} label={c.status_label} />
                    </div>
                    <div className="mt-1.5 font-medium text-ink">{c.title}</div>
                    <div className="mt-2 flex items-end justify-between gap-3">
                      <Judgement c={c} o={byNo.get(c.case_no)} />
                      <DueDate today={today} date={c.desired_date} status={c.status} />
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </>
  );
}
