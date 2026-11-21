import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CheckCircle2, ChevronRight, Clock3, FileCheck2, MessageCircleQuestion, Undo2, type LucideIcon } from "lucide-react";
import type { Schemas } from "@/api/client";
import { Panel } from "@/components/ui/Panel";
import { ErrorState, RowsSkeleton } from "@/components/ui/States";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";
import { CaseNo } from "../cases/common";

type Todo = Schemas["TodoOut"];

const KIND: Record<Todo["kind"], { icon: LucideIcon; tone: string; label: string }> = {
  returned: { icon: Undo2, tone: "bg-warn-soft text-warn-ink", label: "差し戻し" },
  review: { icon: FileCheck2, tone: "bg-accent-soft text-accent-ink", label: "見積の確認" },
  unclear: { icon: MessageCircleQuestion, tone: "bg-warn-soft text-warn-ink", label: "照会の回答" },
  overdue: { icon: Clock3, tone: "bg-sunken text-ink-2", label: "回答期限切れ" },
};

/** 購買担当：自分が動かないと進まないもの。急ぐ順に、押せばその案件へ。 */
export function TodayPanel() {
  const todos = useQuery(q.homeTodos());
  return (
    <Panel title="今日やること" meta={todos.data?.length ? `${todos.data.length} 件` : undefined} flush>
      {todos.isPending ? (
        <RowsSkeleton rows={2} />
      ) : todos.isError ? (
        <ErrorState error={todos.error} onRetry={() => todos.refetch()} />
      ) : todos.data.length === 0 ? (
        <div className="flex items-center gap-3 px-5 pb-4">
          <CheckCircle2 className="size-5 shrink-0 text-pass-ink" aria-hidden />
          <div>
            <p className="text-sm text-ink">急ぎの作業はありません</p>
            <p className="text-xs text-ink-3">見積が届いたり、差し戻されたりすると、ここに出ます。</p>
          </div>
        </div>
      ) : (
        <ul className="appear">
          {todos.data.map((t, i) => {
            const k = KIND[t.kind];
            return (
              <li key={`${t.kind}-${t.case_no}-${i}`} className="border-t border-line first:border-t-0">
                <Link
                  to="/cases/$caseNo"
                  params={{ caseNo: t.case_no }}
                  className="group flex items-center gap-3.5 px-5 py-3 transition-colors duration-150 hover:bg-panel-2"
                >
                  <span aria-hidden className={cx("grid size-8 shrink-0 place-items-center rounded-lg", k.tone)}>
                    <k.icon className="size-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 items-baseline gap-2">
                      <span className="truncate text-sm font-medium text-ink">{t.title}</span>
                      <CaseNo value={t.case_no} />
                    </div>
                    <div className="truncate text-xs text-ink-2">
                      <span className="font-medium text-ink">{k.label}</span>：{t.text}
                    </div>
                  </div>
                  <ChevronRight className="size-4 shrink-0 text-ink-3 transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden />
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
