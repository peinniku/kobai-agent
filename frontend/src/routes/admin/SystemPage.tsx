import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CheckCircle2, ChevronRight, CircleAlert, LoaderCircle, RefreshCw, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { api, type Schemas, unwrap } from "@/api/client";
import { useCrumbs } from "@/components/shell/crumbs";
import { Button } from "@/components/ui/Button";
import { Meter } from "@/components/ui/Meter";
import { PageTitle, Panel } from "@/components/ui/Panel";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";

type System = Pick<Schemas["SystemOut"], "problems" | "checked_at">;
type Item = Schemas["SystemItemOut"];

export const systemQuery = {
  queryKey: ["admin", "system"],
  queryFn: async () => unwrap(await api.GET("/api/admin/system")),
  refetchInterval: 30_000,
} as const;

const LEVEL_ICON = {
  ok: <CheckCircle2 className="size-4 text-pass-ink" aria-hidden />,
  warn: <TriangleAlert className="size-4 text-warn-ink" aria-hidden />,
  error: <CircleAlert className="size-4 text-fail-ink" aria-hidden />,
} as Record<string, React.ReactNode>;

function ProblemRow({ p }: { p: Item }) {
  const body = (
    <>
      {LEVEL_ICON[p.level]}
      <span className="min-w-0 flex-1">
        <span className="block text-sm text-ink">{p.label}</span>
        <span className="block truncate text-xs text-ink-2">
          {p.value}
          {p.case_no && <span className="font-mono text-ink-3">・{p.case_no}</span>}
        </span>
      </span>
      {p.case_no && <ChevronRight className="size-4 shrink-0 text-ink-3" aria-hidden />}
    </>
  );
  return p.case_no ? (
    <Link to="/cases/$caseNo" params={{ caseNo: p.case_no }} className="flex items-center gap-3 px-5 py-2.5 transition-colors duration-150 hover:bg-panel-2">
      {body}
    </Link>
  ) : (
    <div className="flex items-center gap-3 px-5 py-2.5">{body}</div>
  );
}

/** いま確かめてほしいこと。なければ「すべて正常」と 1 行で。ホームでも使う。 */
export function ProblemsPanel({ s, compact = false }: { s: System; compact?: boolean }) {
  if (!s.problems.length) {
    return (
      <Panel>
        <p className="flex items-center gap-2.5 text-sm text-ink">
          <CheckCircle2 className="size-5 text-pass-ink" aria-hidden />
          すべて正常に動いています
          <span className="num ml-auto text-xs text-ink-3">{formatDateTime(s.checked_at)} 時点</span>
        </p>
      </Panel>
    );
  }
  const list = compact ? s.problems.slice(0, 4) : s.problems;
  return (
    <Panel
      title="確かめてほしいこと"
      meta={`${s.problems.length} 件`}
      action={compact ? <Link to="/admin/system" className="text-xs font-medium text-accent-ink hover:underline">システム状態へ</Link> : undefined}
      flush
    >
      <ul className="appear">
        {list.map((p, i) => (
          <li key={i} className="border-t border-line first:border-t-0">
            <ProblemRow p={p} />
          </li>
        ))}
      </ul>
      {compact && s.problems.length > list.length && <p className="px-5 pt-1 pb-2 text-xs text-ink-3">ほか {s.problems.length - list.length} 件</p>}
    </Panel>
  );
}

/** システム状態（管理者）：問題があるもの → 正常な項目（docs/m6_operations.md §6）。 */
export function SystemPage() {
  useCrumbs(["システム状態"], "system");
  const qc = useQueryClient();
  const s = useQuery(systemQuery);
  const check = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/admin/system/check")),
    onSuccess: (got) => {
      const n = (got.overdue ?? 0) + (got.stuck ?? 0) + (got.budget ?? 0);
      toast.success(n ? `点検しました：知らせることが ${n} 件ありました` : "点検しました：新しく知らせることはありません");
      void qc.invalidateQueries({ queryKey: ["admin", "system"] });
    },
  });

  return (
    <div>
      <PageTitle
        title="システム状態"
        meta={<span>30 秒ごとに見直します。回答期限切れ・読み取りの詰まり・AI の上限額は、5 分ごとの点検で担当者に知らせます。</span>}
        actions={
          <Button variant="secondary" size="sm" onClick={() => check.mutate()} disabled={check.isPending}>
            {check.isPending ? <LoaderCircle className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
            いま点検する
          </Button>
        }
      />
      {s.isPending ? (
        <Skeleton className="h-64 w-full rounded-xl" />
      ) : s.isError ? (
        <ErrorState error={s.error} onRetry={() => s.refetch()} />
      ) : (
        <div className="space-y-5">
          <ProblemsPanel s={s.data} />
          <div className="grid items-start gap-5 lg:grid-cols-2 xl:grid-cols-3">
            {s.data.sections.map((sec) => (
              <Panel
                key={sec.key}
                title={
                  <span className="inline-flex items-center gap-2">
                    {LEVEL_ICON[sec.level]}
                    {sec.title}
                  </span>
                }
                flush
              >
                {sec.meter && (
                  <div className="px-5 pb-3">
                    <div className="num mb-1.5 flex justify-between text-xs text-ink-3">
                      <span>今日の AI の費用（上限に対して）</span>
                      <span>
                        {Math.round(((sec.meter[0] ?? 0) / (sec.meter[1] || 1)) * 100)}%
                      </span>
                    </div>
                    <Meter
                      value={sec.meter[0] ?? 0}
                      max={sec.meter[1] || 1}
                      threshold={(sec.meter[1] || 1) * 0.8}
                      tone={sec.level === "error" ? "fail" : sec.level === "warn" ? "warn" : "accent"}
                      label="今日の AI の費用"
                    />
                  </div>
                )}
                <dl className="border-t border-line">
                  {sec.items.map((i, k) => (
                    <div key={k} className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)] gap-x-4 border-b border-line px-5 py-2.5 last:border-b-0">
                      <dt className="text-sm text-ink-2">{i.label}</dt>
                      <dd className={cx("num min-w-0 text-sm", i.level === "ok" ? "text-ink" : i.level === "warn" ? "font-medium text-warn-ink" : "font-medium text-fail-ink")}>
                        {i.case_no ? (
                          <Link to="/cases/$caseNo" params={{ caseNo: i.case_no }} className="hover:underline">
                            {i.value}
                          </Link>
                        ) : (
                          i.value
                        )}
                      </dd>
                    </div>
                  ))}
                </dl>
              </Panel>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
