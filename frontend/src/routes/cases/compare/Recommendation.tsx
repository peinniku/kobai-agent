import { Link } from "@tanstack/react-router";
import { FileText, Lock, Truck, Wallet } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/Button";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateShort, formatNumber } from "@/lib/format";
import { arrivalCell, budgetCell, type Evaluation, headlineReason } from "./model";
import { canChart, TradeoffChart } from "./TradeoffChart";
import { useSelection } from "../application/api";

const shortName = (n: string) => n.replace(/(株式会社|合同会社|有限会社)/g, "").trim();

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

/** 申請書に理由を書く必要があること（判定エンジンが選んだ発注先から出す）と、合算の確認 */
function attention(ev: Evaluation): string[] {
  const notes = ev.required_reasons.map((r) => r.label);
  if (ev.aggregation) notes.push(`${ev.aggregation.case_nos.join("、")} と合算して決裁（分割発注の確認）`);
  return notes;
}

const OPEN_STATUSES = new Set(["drafting", "pending_approval", "returned", "approved"]);

/** 申請書へ進むボタン：作成前は「作る」、作成後は「開く」。 */
function ApplicationAction({ caseNo, caseStatus, canEdit, supplier }: { caseNo: string; caseStatus: string; canEdit: boolean; supplier: string }) {
  const started = OPEN_STATUSES.has(caseStatus);
  if (!canEdit && !started) return null;
  const label = started ? (canEdit ? "申請書を開く" : "申請書を見る") : `${supplier}で申請書を作る`;
  return (
    <div className="mt-5 flex flex-wrap items-center gap-3">
      <Button asChild variant={started && caseStatus !== "returned" ? "secondary" : "primary"}>
        <Link to="/cases/$caseNo/application" params={{ caseNo }}>
          <FileText className="size-4" aria-hidden />
          {label}
        </Link>
      </Button>
      {!started && <span className="text-xs text-ink-3">エージェントが理由の下書きを書き、数字を事実と照らし合わせます</span>}
    </div>
  );
}

/** 推薦以外を発注先に選んでいるとき、その旨と「推薦に戻す」。 */
function ChosenNote({ ev, caseNo, canEdit }: { ev: Evaluation; caseNo: string; canEdit: boolean }) {
  const select = useSelection(caseNo);
  const chosen = ev.quotes.find((q) => q.chosen);
  if (!chosen || chosen.id === ev.recommendation.quote_id) return null;
  const optional = Object.fromEntries(ev.quotes.map((q) => [q.id, q.options.filter((o) => o.selected).map((o) => o.id)]));
  return (
    <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-accent-soft px-3.5 py-2.5 text-sm text-accent-ink">
      <span>
        発注先には <b className="font-semibold">{chosen.supplier.name}</b> を選んでいます（推薦と異なる選択）
      </span>
      {canEdit && (
        <button type="button" className="text-xs font-medium underline-offset-2 hover:underline" onClick={() => select.mutate({ quote: null, optional })}>
          推薦に戻す
        </button>
      )}
    </div>
  );
}

/** 案件の結論。推薦・保留・対象外のどれかを、根拠の数字と一緒に最初に見せる。 */
export function Recommendation({ ev, caseNo, caseStatus, canEdit, canAct }: {
  ev: Evaluation;
  caseNo: string;
  caseStatus: string;
  canEdit: boolean;
  canAct: boolean;
}) {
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
          <Metric
            label="決裁"
            value={ev.approval_route.map((s) => s.title).join(" → ") || ev.tier_title || "—"}
            sub={ev.approval_route.map((s) => s.approver_name).join(" → ") || ev.approver_name}
          />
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

        <ChosenNote ev={ev} caseNo={caseNo} canEdit={canEdit} />
        <ApplicationAction
          caseNo={caseNo}
          caseStatus={caseStatus}
          canEdit={canEdit}
          supplier={shortName((ev.quotes.find((q) => q.chosen) ?? rec).supplier.name)}
        />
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
