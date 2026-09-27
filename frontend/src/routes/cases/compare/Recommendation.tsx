import { Lock, Truck, Wallet } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/Button";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateShort, formatNumber } from "@/lib/format";
import { arrivalCell, budgetCell, type Evaluation, headlineReason, otherNotes } from "./model";
import { canChart, TradeoffChart } from "./TradeoffChart";

const PRIORITY_LABEL = { cost: "コスト優先", delivery: "納期優先" } as const;

function Metric({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "fail" | "pass" }) {
  return (
    <div className="min-w-0">
      <div className="text-xs text-ink-3">{label}</div>
      <div className="num mt-0.5 text-lg font-semibold whitespace-nowrap text-ink">{value}</div>
      {sub && <div className={cx("num text-xs", tone === "fail" ? "text-fail-ink" : "text-ink-2")}>{sub}</div>}
    </div>
  );
}

/** 申請書に理由を書く必要があること（推薦の要確認・案件全体の要確認） */
function attention(ev: Evaluation): string[] {
  const rec = ev.quotes.find((q) => q.id === ev.recommendation.quote_id);
  const notes: string[] = [];
  if (ev.recommendation.premium > 0) notes.push(`最安ではない理由（${PRIORITY_LABEL[ev.recommendation.priority]}）`);
  for (const f of ev.case_findings) {
    if (f.result !== "warn") continue;
    if (f.rule_id === "R-A4" && ev.aggregation) notes.push(`${ev.aggregation.case_nos.join("、")} と合算して決裁（分割発注の確認）`);
    else if (f.rule_id === "R-A2") notes.push("相見積の社数が足りない理由（特命理由）");
    else notes.push(f.title);
  }
  if (rec) for (const n of otherNotes(rec)) if (n.verdict === "warn") notes.push(n.text);
  return notes;
}

/** 案件の結論。推薦・保留・対象外のどれかを、根拠の数字と一緒に最初に見せる。 */
export function Recommendation({ ev, canAct }: { ev: Evaluation; canAct: boolean }) {
  const r = ev.recommendation;
  const rec = ev.quotes.find((q) => q.id === r.quote_id);

  if (r.out_of_scope) {
    return (
      <section className="rounded-xl bg-panel p-5 shadow-card">
        <div className="flex gap-3">
          <VerdictGlyph verdict="out_of_scope" size={20} className="mt-0.5" />
          <div>
            <h2 className="text-base font-semibold text-ink">この購買は規程の対象外です</h2>
            <p className="mt-1 text-sm text-ink-2">{ev.case_findings.find((f) => f.rule_id === "R-A1")?.message}。設備投資の手続きへ案内し、この案件は取り下げます。</p>
          </div>
        </div>
      </section>
    );
  }

  if (!rec || r.hold) {
    const waiting = ev.quotes.filter((q) => q.status === "waiting");
    return (
      <section className={cx("rounded-xl bg-panel shadow-card", canChart(ev) && "lg:grid lg:grid-cols-[minmax(0,1fr)_360px]")}>
        <div className="p-5">
          <div className="flex items-center gap-2">
            <span className="inline-flex h-6 items-center gap-1.5 rounded-full bg-info-soft px-2.5 text-xs font-medium text-info-ink">
              <VerdictGlyph verdict="missing" size={13} />
              推薦を保留
            </span>
            <span className="text-xs text-ink-3">{PRIORITY_LABEL[r.priority]}</span>
          </div>
          <h2 className="mt-3 text-lg font-semibold text-ink">{ev.quotes.length ? "足りない情報がそろえば推薦できます" : "見積がまだ届いていません"}</h2>
          {waiting.length > 0 && (
            <ul className="mt-3 space-y-2">
              {waiting.map((q) => (
                <li key={q.id} className="flex items-center gap-2 text-sm text-ink">
                  <VerdictGlyph verdict="missing" size={15} />
                  <span className="font-medium">{q.supplier.name}</span>
                  <span className="text-ink-2">{headlineReason(q)}</span>
                </li>
              ))}
            </ul>
          )}
          {canAct && waiting.length > 0 && (
            <div className="mt-5 flex flex-wrap items-center gap-3">
              <Button variant="primary" disabled>
                <Lock className="size-3.5" aria-hidden />
                仕入先に照会する
              </Button>
              <span className="text-xs text-ink-3">照会メールの送信は次のリリースで使えます</span>
            </div>
          )}
        </div>
        {canChart(ev) && (
          <div className="border-t border-line p-4 lg:border-t-0 lg:border-l">
            <TradeoffChart ev={ev} />
          </div>
        )}
      </section>
    );
  }

  const budget = budgetCell(rec, ev.budget_amount);
  const arrival = arrivalCell(rec, ev.desired_date);
  const notes = attention(ev);
  return (
    <section className={cx("overflow-hidden rounded-xl bg-panel shadow-card", canChart(ev) && "lg:grid lg:grid-cols-[minmax(0,1fr)_360px]")}>
      <div className="p-5 lg:p-6">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex h-6 items-center rounded-full bg-accent px-2.5 text-xs font-semibold text-on-accent">推薦</span>
          <span className="inline-flex h-6 items-center gap-1 rounded-full bg-accent-soft px-2.5 text-xs font-medium text-accent-ink">
            {r.priority === "delivery" ? <Truck className="size-3.5" aria-hidden /> : <Wallet className="size-3.5" aria-hidden />}
            {PRIORITY_LABEL[r.priority]}
          </span>
        </div>
        <h2 className="mt-3 text-xl font-semibold tracking-[-0.01em] text-ink">{rec.supplier.name}</h2>
        <p className="mt-1 text-sm text-ink-2">{r.reason}</p>

        <div className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
          <Metric label="総調達コスト" value={`${formatNumber(rec.total ?? 0)}円`} sub={r.premium > 0 ? `最安 +${formatNumber(r.premium)}円` : "最安"} />
          <Metric label="着荷予定" value={rec.arrival ? formatDateShort(rec.arrival) : "—"} sub={arrival.sub} />
          <Metric label="予算" value={budget.text} sub={budget.sub} tone={budget.verdict === "fail" ? "fail" : "pass"} />
          <Metric label="決裁" value={ev.tier_title ?? "—"} sub={ev.approver_name} />
        </div>

        {notes.length > 0 && (
          <div className="mt-5 rounded-lg bg-warn-soft px-3.5 py-3">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-warn-ink">
              <VerdictGlyph verdict="warn" size={13} />
              申請書に理由を書くこと
            </div>
            <ul className="mt-1.5 space-y-0.5 pl-5 text-sm text-ink">
              {notes.map((n) => (
                <li key={n} className="list-disc marker:text-warn">
                  {n}
                </li>
              ))}
            </ul>
          </div>
        )}

        {canAct && (
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button variant="primary" disabled>
              <Lock className="size-3.5" aria-hidden />
              この仕入先で申請書を作る
            </Button>
            <span className="text-xs text-ink-3">申請書の作成は次のリリースで使えます</span>
          </div>
        )}
      </div>
      {canChart(ev) && (
        <div className="flex flex-col border-t border-line bg-panel-2 p-4 lg:border-t-0 lg:border-l">
          <div className="mb-1 text-xs font-medium text-ink-2">コストと納期</div>
          <TradeoffChart ev={ev} className="flex flex-1 items-center" />
        </div>
      )}
    </section>
  );
}
