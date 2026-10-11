import { useQuery } from "@tanstack/react-query";
import { useCrumbs } from "@/components/shell/crumbs";
import { PageTitle, Panel } from "@/components/ui/Panel";
import { ErrorState, RowsSkeleton } from "@/components/ui/States";
import { formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";

const man = (yen: number) => `${formatNumber(yen / 10_000)} 万円`;

/** 決裁区分（第 18 条）。規程の値なので、画面からは変えない。 */
export function ApprovalTiersPage() {
  useCrumbs(["決裁区分"], "tiers");
  const t = useQuery(q.approvalTiers());
  return (
    <div className="max-w-3xl">
      <PageTitle title="決裁区分" meta="申請の金額で、承認する人が決まります（第18条）。規程の値なので、ここでは変えられません" />
      <Panel flush>
        {t.isPending ? (
          <RowsSkeleton rows={4} />
        ) : t.isError ? (
          <ErrorState error={t.error} onRetry={() => t.refetch()} />
        ) : (
          <ol>
            {t.data.map((r, i) => (
              <li key={r.tier} className="flex items-center gap-4 border-t border-line px-5 py-3.5 first:border-t-0">
                <span className="num grid size-7 shrink-0 place-items-center rounded-full bg-accent-soft text-xs font-semibold text-accent-ink">{i + 1}</span>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium text-ink">{r.title}</div>
                  <div className="text-xs text-ink-3">{r.approver_name}</div>
                </div>
                <div className="num text-right text-sm text-ink-2">
                  {r.max_amount == null ? `${man(r.min_amount)} 以上` : r.min_amount === 0 ? `${man(r.max_amount)} 未満` : `${man(r.min_amount)} 以上 ${man(r.max_amount)} 未満`}
                </div>
              </li>
            ))}
          </ol>
        )}
      </Panel>
      <p className="mt-3 text-xs leading-5 text-ink-3">
        決裁はその区分の決裁者が 1 人で行います。第10条の基準に届かない取引先を選ぶときは、区分に関わらず調達部長の承認が加わります。
        同じ部門・同じ品類で 30 日以内に起票された案件は、合算した額で区分を決めます（第16条）。
      </p>
    </div>
  );
}
