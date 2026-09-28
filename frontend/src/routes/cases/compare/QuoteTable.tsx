import { Link } from "@tanstack/react-router";
import { Award, CalendarClock, Check, FileText, ListChecks, PackagePlus, TriangleAlert, Wallet, Wallet2, type LucideIcon } from "lucide-react";
import { Tip } from "@/components/ui/Tooltip";
import { type Verdict, VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { useSelection } from "../application/api";
import {
  arrivalCell,
  budgetCell,
  type Cell,
  costCell,
  type Evaluation,
  headlineReason,
  orderQuotes,
  otherNotes,
  type QuoteEval,
  requirementCell,
  STATUS_LABEL,
  supplierCell,
} from "./model";

type Row = {
  key: string;
  label: string;
  icon: LucideIcon;
  hint: string; // 根拠の条文（ツールチップだけに出す）
  cell: (q: QuoteEval, ev: Evaluation) => Cell;
  big?: boolean;
  priority?: "cost" | "delivery";
};

const ROWS: Row[] = [
  { key: "cost", label: "総調達コスト", icon: Wallet, hint: "本体に送料・必須の付帯費用を足した額（第3条・第9条）", cell: (q) => costCell(q), big: true, priority: "cost" },
  { key: "budget", label: "予算", icon: Wallet2, hint: "依頼書の予算額と比べる（第12条）", cell: (q, ev) => budgetCell(q, ev.budget_amount) },
  { key: "arrival", label: "着荷予定", icon: CalendarClock, hint: "希望納期に間に合うか（第11条）", cell: (q, ev) => arrivalCell(q, ev.desired_date), priority: "delivery" },
  { key: "supplier", label: "仕入先", icon: Award, hint: "取引状態と直近 12 か月の納期遵守率（第6条・第10条）", cell: (q) => supplierCell(q) },
  { key: "req", label: "必須条件", icon: ListChecks, hint: "依頼書の必須条件を満たすか（第9条）", cell: (q) => requirementCell(q) },
];

const CELL_BG: Partial<Record<Verdict, string>> = {
  fail: "bg-fail-soft",
  missing: "bg-info-soft",
  warn: "bg-warn-soft",
};

const STATUS_PILL: Record<QuoteEval["status"], string> = {
  recommended: "bg-accent text-on-accent",
  candidate: "bg-sunken text-ink-2",
  waiting: "bg-info-soft text-info-ink",
  excluded: "bg-fail-soft text-fail-ink",
};

function CellView({ c, big }: { c: Cell; big?: boolean }) {
  const quiet = c.verdict === "pass" || c.verdict === null;
  return (
    <div className="flex items-start gap-2">
      {!quiet && c.verdict && <VerdictGlyph verdict={c.verdict} size={15} className={big ? "mt-1.5" : "mt-[3px]"} />}
      <div className="min-w-0">
        <div className={cx("num", big ? "text-xl leading-7 font-semibold tracking-[-0.01em]" : "text-sm font-medium", "text-ink")}>{c.text}</div>
        {c.sub && <div className="num mt-0.5 text-xs leading-[18px] text-ink-2">{c.sub}</div>}
      </div>
    </div>
  );
}

function Notes({ q }: { q: QuoteEval }) {
  const notes = otherNotes(q);
  if (!notes.length) return <span className="text-sm text-ink-3">なし</span>;
  return (
    <ul className="space-y-1">
      {notes.map((n) => (
        <li key={n.text} className="flex gap-1.5 text-sm text-ink">
          <VerdictGlyph verdict={n.verdict} size={14} className="mt-[3px]" />
          {n.text}
        </li>
      ))}
    </ul>
  );
}

/** 見積の比較：仕入先を列に、購買担当が見る項目を行に並べる。問題のあるセルだけ色が付く。 */
export function QuoteTable({ ev, caseNo, canEdit = false }: { ev: Evaluation; caseNo: string; canEdit?: boolean }) {
  const quotes = orderQuotes(ev);
  const select = useSelection(caseNo);
  const optional = Object.fromEntries(ev.quotes.map((q) => [q.id, q.options.filter((o) => o.selected).map((o) => o.id)]));
  const choose = (id: string) => select.mutate({ quote: id === ev.recommendation.quote_id ? null : id, optional });
  const toggle = (qid: string, oid: string) =>
    select.mutate({
      quote: ev.selected ?? null,
      optional: { ...optional, [qid]: optional[qid]?.includes(oid) ? optional[qid]!.filter((x) => x !== oid) : [...(optional[qid] ?? []), oid] },
    });
  const hasOptional = ev.quotes.some((q) => q.options.some((o) => !o.required_for));
  const cheapest = ev.recommendation.cheapest_quote_id;
  const earliest = quotes
    .filter((q) => q.status === "recommended" || q.status === "candidate")
    .sort((a, b) => Date.parse(a.arrival ?? "9999") - Date.parse(b.arrival ?? "9999"))[0]?.id;

  return (
    <section aria-labelledby="compare-title" className="rounded-xl bg-panel shadow-card">
      <header className="flex items-baseline gap-2.5 px-5 pt-4 pb-3">
        <h2 id="compare-title" className="text-base font-semibold text-ink">
          見積の比較
        </h2>
        <span className="text-xs text-ink-3">
          {quotes.length} 社・{ev.quantity.toLocaleString()} {ev.unit}・税抜
        </span>
      </header>

      {/* デスクトップ：表 */}
      <div className="relative hidden overflow-x-auto px-2 pb-2 md:block">
        <table className="w-full min-w-[720px] border-separate border-spacing-0 text-left">
          <thead>
            <tr>
              <th className="w-40 px-3 pb-3"><span className="sr-only">項目</span></th>
              {quotes.map((q) => (
                <th key={q.id} scope="col" className={cx("px-3 pt-3 pb-3 align-top font-normal", q.status === "recommended" && "rounded-t-lg bg-accent-soft")}>
                  <span className={cx("inline-flex h-5 items-center rounded-full px-2 text-2xs font-semibold", STATUS_PILL[q.status])}>{STATUS_LABEL[q.status]}</span>
                  <SupplierLink caseNo={caseNo} quoteKey={q.id} name={q.supplier.name} className="mt-1.5" />
                  {canEdit && <Chooser q={q} onChoose={() => choose(q.id)} busy={select.isPending} />}
                  <div className="mt-0.5 text-xs text-ink-3">
                    {headlineReason(q) ?? `${q.format_label}の見積`}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ROWS.map((row) => (
              <tr key={row.key}>
                <th scope="row" className="border-t border-line px-3 py-3 align-top font-normal">
                  <Tip content={row.hint} side="right">
                    <span className="inline-flex cursor-help items-center gap-2 text-sm text-ink-2">
                      <row.icon className="size-4 shrink-0 text-ink-3" aria-hidden />
                      {row.label}
                    </span>
                  </Tip>
                  {row.priority === ev.recommendation.priority && (
                    <span className="mt-1 ml-6 block w-fit rounded-full bg-accent-soft px-1.5 text-2xs font-medium text-accent-ink">優先</span>
                  )}
                </th>
                {quotes.map((q) => {
                  const c = row.cell(q, ev);
                  const tag =
                    (row.key === "cost" && q.id === cheapest && "最安") || (row.key === "arrival" && q.id === earliest && "最短") || null;
                  return (
                    <td
                      key={q.id}
                      className={cx(
                        "border-t border-line px-3 py-3 align-top",
                        q.status === "recommended" && "bg-accent-soft",
                        c.verdict && q.status !== "recommended" && CELL_BG[c.verdict],
                      )}
                    >
                      <CellView c={c} big={row.big} />
                      {tag && <span className="mt-1.5 inline-block rounded-full bg-panel px-1.5 text-2xs font-medium text-ink-2 ring-1 ring-line-2">{tag}</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
            {hasOptional && (
              <tr>
                <th scope="row" className="border-t border-line px-3 py-3 align-top font-normal">
                  <span className="inline-flex items-center gap-2 text-sm text-ink-2">
                    <PackagePlus className="size-4 shrink-0 text-ink-3" aria-hidden />
                    任意オプション
                  </span>
                </th>
                {quotes.map((q) => (
                  <td key={q.id} className={cx("border-t border-line px-3 py-3 align-top", q.status === "recommended" && "bg-accent-soft")}>
                    <OptionalOptions q={q} canEdit={canEdit} onToggle={(oid) => toggle(q.id, oid)} busy={select.isPending} />
                  </td>
                ))}
              </tr>
            )}
            <tr>
              <th scope="row" className="border-t border-line px-3 py-3 align-top font-normal">
                <span className="inline-flex items-center gap-2 text-sm text-ink-2">
                  <TriangleAlert className="size-4 text-ink-3" aria-hidden />
                  その他
                </span>
              </th>
              {quotes.map((q) => (
                <td key={q.id} className={cx("border-t border-line px-3 py-3 align-top", q.status === "recommended" && "rounded-b-lg bg-accent-soft")}>
                  <Notes q={q} />
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>

      {/* スマホ：仕入先ごとのカード */}
      <ul className="space-y-3 px-4 pb-4 md:hidden">
        {quotes.map((q) => (
          <li key={q.id} className={cx("rounded-lg border p-4", q.status === "recommended" ? "border-accent-line bg-accent-soft" : "border-line")}>
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <SupplierLink caseNo={caseNo} quoteKey={q.id} name={q.supplier.name} />
                <div className="text-xs text-ink-3">{headlineReason(q) ?? `${q.format_label}の見積`}</div>
                {canEdit && <Chooser q={q} onChoose={() => choose(q.id)} busy={select.isPending} />}
              </div>
              <span className={cx("inline-flex h-5 shrink-0 items-center rounded-full px-2 text-2xs font-semibold", STATUS_PILL[q.status])}>{STATUS_LABEL[q.status]}</span>
            </div>
            <dl className="mt-3 space-y-2.5">
              {ROWS.map((row) => (
                <div key={row.key} className="grid grid-cols-[6rem_minmax(0,1fr)] gap-3">
                  <dt className="flex items-start gap-1.5 text-xs text-ink-3">
                    <row.icon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                    <span>
                      {row.label}
                      {row.priority === ev.recommendation.priority && (
                        <span className="mt-0.5 block text-2xs font-medium text-accent-ink">優先</span>
                      )}
                    </span>
                  </dt>
                  <dd>
                    <CellView c={row.cell(q, ev)} big={row.big} />
                  </dd>
                </div>
              ))}
              {otherNotes(q).length > 0 && (
                <div className="grid grid-cols-[6rem_minmax(0,1fr)] gap-3">
                  <dt className="flex items-center gap-1.5 text-xs text-ink-3">
                    <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
                    その他
                  </dt>
                  <dd>
                    <Notes q={q} />
                  </dd>
                </div>
              )}
            </dl>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** 仕入先名から、その見積の原本と読み取り結果（確認画面）へ。 */
function SupplierLink({ caseNo, quoteKey, name, className }: { caseNo: string; quoteKey: string; name: string; className?: string }) {
  return (
    <Link
      to="/cases/$caseNo/quotes/$key"
      params={{ caseNo, key: quoteKey }}
      title="原本と読み取り結果を見る"
      className={cx("group/sup flex items-start gap-1 text-sm leading-5 font-semibold text-ink hover:text-accent-ink", className)}
    >
      <span className="underline-offset-2 group-hover/sup:underline">{name}</span>
      <FileText className="mt-0.5 size-3.5 shrink-0 text-ink-3 transition-colors duration-150 group-hover/sup:text-accent-ink" aria-hidden />
    </Link>
  );
}

/** 発注先にするボタン。選べない見積（予算超過など）には出さない。 */
function Chooser({ q, onChoose, busy }: { q: QuoteEval; onChoose: () => void; busy: boolean }) {
  if (q.chosen) {
    return (
      <span className="mt-2 inline-flex h-6 items-center gap-1 rounded-full bg-ink px-2 text-2xs font-semibold text-panel">
        <Check className="size-3" aria-hidden />
        発注先
      </span>
    );
  }
  if (!q.selectable) return null;
  return (
    <button
      type="button"
      disabled={busy}
      onClick={onChoose}
      className="press mt-2 inline-flex h-6 items-center rounded-full px-2 text-2xs font-medium text-ink-2 ring-1 ring-line-2 transition-colors duration-150 hover:bg-panel hover:text-ink disabled:opacity-60"
    >
      発注先にする
    </button>
  );
}

/** 必須条件に要らないオプション。付けると総調達コストに入る（付けたかどうかは記録に残る）。 */
function OptionalOptions({ q, canEdit, onToggle, busy }: { q: QuoteEval; canEdit: boolean; onToggle: (id: string) => void; busy: boolean }) {
  const opts = q.options.filter((o) => !o.required_for);
  if (!opts.length) return <span className="text-sm text-ink-3">なし</span>;
  return (
    <ul className="space-y-1.5">
      {opts.map((o) => (
        <li key={o.id}>
          <label className={cx("flex items-start gap-2 text-sm", canEdit ? "cursor-pointer" : "cursor-default")}>
            <input
              type="checkbox"
              aria-label={`${o.name}を付ける`}
              checked={o.selected}
              disabled={!canEdit || busy}
              onChange={() => onToggle(o.id)}
              className="mt-[3px] size-3.5 accent-[var(--accent)]"
            />
            <span className="min-w-0">
              <span className="block text-ink">{o.name}</span>
              <span className="num text-xs text-ink-3">+{(o.unit_price * o.quantity).toLocaleString()}円</span>
            </span>
          </label>
        </li>
      ))}
    </ul>
  );
}
