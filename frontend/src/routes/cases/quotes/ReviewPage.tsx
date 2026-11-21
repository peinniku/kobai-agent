import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ArrowLeft, Check, LoaderCircle, PenLine, RotateCcw, X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useCallback, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { useCrumbs } from "@/components/shell/crumbs";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { type Verdict, VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateLong, formatDateTime, formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";
import { useAuth } from "@/lib/auth";
import { useWorkTimer } from "@/lib/worktime";
import { useQuoteActions } from "./actions";
import { OriginalView } from "./OriginalView";
import {
  type Draft,
  type Extraction,
  QUOTE_STATUS_LABEL,
  REQUIREMENT_LABEL,
  SHIPPING_LABEL,
  covers,
  findSegment,
  sourceLabel,
} from "./model";

type Editor =
  | { kind: "text" | "number" | "date"; initial: string; path: string; toValue?: (s: string) => unknown }
  | { kind: "select"; initial: string; path: string; options: { value: string; label: string }[]; toValue?: (s: string) => unknown }
  | { kind: "shipping"; path: "shipping"; value: Draft["shipping"] }
  | { kind: "delivery"; path: "delivery"; value: Draft["delivery"] };

type Ctx = {
  ex: Extraction;
  draft: Draft;
  selected: string | null;
  select: (key: string) => void;
  canEdit: boolean;
  save: (path: string, value: unknown) => Promise<void>;
  saving: boolean;
};

const num = (s: string) => {
  const n = Number(s.normalize("NFKC").replace(/[,\s円¥]/g, ""));
  if (!Number.isFinite(n)) throw new Error("数字で入れてください");
  return Math.round(n);
};

/** 見積 1 通の確認画面：原本（左）と読み取った値（右）を並べ、直して、確定する。 */
export function ReviewPage() {
  const { caseNo, key } = useParams({ from: "/app/cases/$caseNo/quotes/$key" });
  const { user: me } = useAuth();
  useWorkTimer(caseNo, "read", me?.role === "buyer");
  useCrumbs(
    [
      <Link key="c" to="/cases" className="hover:text-ink">案件</Link>,
      <Link key="n" to="/cases/$caseNo" params={{ caseNo }} className="hover:text-ink">{caseNo}</Link>,
      `見積 ${key}`,
    ],
    `${caseNo}/${key}`,
  );
  const ex = useQuery(q.extraction(caseNo, key));
  const detail = useQuery(q.case(caseNo));
  const suppliers = useQuery(q.suppliers());
  const quotes = useQuery(q.quotes(caseNo));
  const view = useQuery({ ...q.documentView(ex.data?.document.id ?? 0), enabled: Boolean(ex.data) });
  const actions = useQuoteActions(caseNo);
  const navigate = useNavigate();
  const [selected, setSelected] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const active = useMemo(
    () => (selected && view.data ? findSegment(view.data.segments, ex.data?.sources[selected]) : undefined),
    [selected, view.data, ex.data],
  );

  if (ex.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-72" />
        <div className="grid gap-5 lg:grid-cols-2">
          <Skeleton className="h-[70vh] rounded-xl" />
          <Skeleton className="h-[70vh] rounded-xl" />
        </div>
      </div>
    );
  }
  if (ex.isError) return <ErrorState error={ex.error} onRetry={() => ex.refetch()} />;
  const x = ex.data;
  const draft = x.draft as unknown as Draft;
  const supplierName = suppliers.data?.find((s) => s.code === draft.supplier_code)?.name ?? draft.supplier_name;

  const ctx: Ctx = {
    ex: x,
    draft,
    selected,
    select: setSelected,
    canEdit: x.can_edit,
    saving: actions.edit.isPending,
    save: async (path, value) => {
      setSaveError(null);
      try {
        await actions.edit.mutateAsync({ key, edits: [{ path, value }] });
      } catch (e) {
        setSaveError(e instanceof Error ? e.message : "保存できませんでした");
        throw e;
      }
    },
  };

  const next = quotes.data?.find((r) => r.status === "review" && r.key !== key);
  const confirm = async () => {
    await actions.confirm.mutateAsync(key);
    if (next) void navigate({ to: "/cases/$caseNo/quotes/$key", params: { caseNo, key: next.key } });
    else void navigate({ to: "/cases/$caseNo", params: { caseNo } });
  };

  const requirementText = new Map(detail.data?.requirements.map((r) => [r.key, r.text]));

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2 pt-1">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-[-0.01em] text-ink">{supplierName ?? "仕入先を確認してください"}</h1>
          <p className="num mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-2">
            <StatusChip status={x.status} />
            <span>{key}</span>
            <span>読み取り：{sourceLabel(x.meta)}</span>
            {x.meta.source === "live" && (
              <span className="text-ink-3">
                {(x.meta.latency_ms / 1000).toFixed(1)} 秒{x.meta.cost_jpy != null && `・約 ${x.meta.cost_jpy.toFixed(2)} 円`}
              </span>
            )}
          </p>
        </div>
        <Button asChild variant="ghost" size="sm">
          <Link to="/cases/$caseNo" params={{ caseNo }}>
            <ArrowLeft className="size-3.5" />
            案件に戻る
          </Link>
        </Button>
      </header>

      {x.error && (
        <div role="status" className="flex items-start gap-2.5 rounded-lg bg-warn-soft px-4 py-3 text-sm text-warn-ink">
          <VerdictGlyph verdict="warn" size={16} className="mt-0.5" />
          <span>{x.error}</span>
        </div>
      )}

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div id="original" className="order-2 min-w-0 scroll-mt-16 lg:sticky lg:top-16 lg:order-1 lg:h-[calc(100dvh-5.5rem)]">
          <OriginalView doc={x.document} active={active} />
        </div>

        <div className="order-1 min-w-0 space-y-4 lg:order-2">
          <a href="#original" className="flex items-center justify-center gap-1.5 rounded-lg bg-panel py-2 text-sm font-medium text-accent-ink shadow-card lg:hidden">
            原本を見る（この下）
          </a>
          {x.issues.length > 0 && <IssueList ctx={ctx} />}

          <Section title="仕入先と見積">
            <FieldRow ctx={ctx} label="仕入先" src="supplier_name" issues={["supplier_name"]}
              value={supplierName ?? <Missing />}
              editor={{ kind: "select", path: "supplier_code", initial: draft.supplier_code ?? "",
                options: (suppliers.data ?? []).map((s) => ({ value: s.code, label: s.name })) }} />
            <FieldRow ctx={ctx} label="見積番号" src="quote_no" value={draft.quote_no ?? <Missing />}
              editor={{ kind: "text", path: "quote_no", initial: draft.quote_no ?? "" }} />
            <FieldRow ctx={ctx} label="発行日" src="issued_on" issues={["issued_on"]}
              value={draft.issued_on ? formatDateLong(draft.issued_on) : <Missing />}
              editor={{ kind: "date", path: "issued_on", initial: draft.issued_on ?? "" }} />
            <FieldRow ctx={ctx} label="有効期限" src="valid_until" issues={["valid_until"]}
              value={draft.valid_until ? formatDateLong(draft.valid_until) : <Missing />}
              editor={{ kind: "date", path: "valid_until", initial: draft.valid_until ?? "" }} />
          </Section>

          <Section title="明細" note={draft.tax_basis === "included" ? "税込の見積を税抜に換算しています" : "税抜"}>
            {draft.lines.length === 0 && <p className="px-4 py-3 text-sm text-ink-3">明細が読み取れていません。</p>}
            {draft.lines.map((li, i) => (
              <div key={i} className="border-t border-line first:border-t-0">
                <FieldRow ctx={ctx} label={`明細 ${i + 1}`} src={`lines[${i}].description`} issues={[`lines[${i}]`]}
                  value={li.description || <Missing />}
                  editor={{ kind: "text", path: `lines[${i}].description`, initial: li.description }} />
                <div className="grid grid-cols-2 sm:grid-cols-4">
                  <FieldRow ctx={ctx} compact label="数量" src={`lines[${i}].quantity`}
                    value={li.quantity != null ? formatNumber(li.quantity) : <Missing />}
                    editor={{ kind: "number", path: `lines[${i}].quantity`, initial: String(li.quantity ?? ""), toValue: num }} />
                  <FieldRow ctx={ctx} compact label="単位" src={`lines[${i}].unit`} issues={[`lines[${i}].unit`]}
                    value={li.unit || "—"}
                    editor={{ kind: "text", path: `lines[${i}].unit`, initial: li.unit }} />
                  <FieldRow ctx={ctx} compact label="単価" src={`lines[${i}].unit_price`}
                    value={li.unit_price != null ? <Money draft={draft} n={li.unit_price} /> : <Missing />}
                    editor={{ kind: "number", path: `lines[${i}].unit_price`, initial: String(li.unit_price ?? ""), toValue: num }} />
                  <FieldRow ctx={ctx} compact label="金額" src={`lines[${i}].amount`}
                    value={li.amount != null ? <Money draft={draft} n={li.amount} /> : <Missing />}
                    editor={{ kind: "number", path: `lines[${i}].amount`, initial: String(li.amount ?? ""), toValue: num }} />
                </div>
              </div>
            ))}
            {ctx.canEdit && (
              <AddLine ctx={ctx} index={draft.lines.length} />
            )}
            <div className="grid border-t border-line sm:grid-cols-2">
              <FieldRow ctx={ctx} compact label="記載の小計" src="stated_subtotal" issues={["stated_subtotal"]}
                value={draft.stated_subtotal != null ? <Money draft={draft} n={draft.stated_subtotal} /> : <Missing />}
                editor={{ kind: "number", path: "stated_subtotal", initial: String(draft.stated_subtotal ?? ""), toValue: num }} />
              <FieldRow ctx={ctx} compact label="値引き" src="discount"
                value={draft.discount ? <Money draft={draft} n={draft.discount} /> : "なし"}
                editor={{ kind: "number", path: "discount", initial: String(draft.discount || ""), toValue: (s) => (s ? num(s) : 0) }} />
            </div>
          </Section>

          <Section title="送料と納期">
            <FieldRow ctx={ctx} label="送料" src={shippingSrc(draft)} issues={["shipping"]}
              value={<ShippingText draft={draft} />}
              editor={{ kind: "shipping", path: "shipping", value: draft.shipping }} />
            <FieldRow ctx={ctx} label="納期" src={draft.delivery.kind === "unspecified" ? "delivery" : "delivery.date"} issues={["delivery"]}
              value={<DeliveryText draft={draft} />}
              editor={{ kind: "delivery", path: "delivery", value: draft.delivery }} />
            <FieldRow ctx={ctx} label="最小発注数量" src="min_order_qty"
              value={draft.min_order_qty != null ? formatNumber(draft.min_order_qty) : "記載なし"}
              editor={{ kind: "number", path: "min_order_qty", initial: String(draft.min_order_qty ?? ""), toValue: (s) => (s ? num(s) : null) }} />
          </Section>

          {draft.options.length > 0 && (
            <Section title="オプション">
              {draft.options.map((o, i) => (
                <FieldRow key={o.id} ctx={ctx} label={o.name} src={`options[${i}].unit_price`}
                  value={<><Money draft={draft} n={o.unit_price} /> × {formatNumber(o.quantity)}</>} />
              ))}
            </Section>
          )}

          <Section title="必須条件">
            {orderRequirements(draft.requirements, detail.data?.requirements.map((r) => r.key)).map(([rid, v]) => (
              <FieldRow key={rid} ctx={ctx} label={requirementText.get(rid) ?? rid} src={`requirements.${rid}`} issues={[`requirements.${rid}`]}
                value={<RequirementText draft={draft} value={v} />}
                editor={{ kind: "select", path: `requirements.${rid}`, initial: v,
                  options: [
                    { value: "base", label: "本体で満たす" },
                    ...draft.options.map((o) => ({ value: `option:${o.id}`, label: `オプション「${o.name}」で満たす` })),
                    { value: "unsatisfiable", label: "満たせない" },
                    { value: "unknown", label: "不明（照会する）" },
                  ] }} />
            ))}
            {Object.keys(draft.requirements).length === 0 && ctx.canEdit && detail.data && (
              <RequirementsFill ctx={ctx} ids={detail.data.requirements.map((r) => r.key)} />
            )}
          </Section>

          {draft.other_notes.length > 0 && (
            <Section title="その他の注意書き">
              <ul className="space-y-1 px-4 py-3 text-sm text-ink-2">
                {draft.other_notes.map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            </Section>
          )}

          <Footer
            ex={x}
            saveError={saveError}
            busy={actions.confirm.isPending || actions.cancel.isPending || actions.restore.isPending}
            actionError={(actions.confirm.error ?? actions.cancel.error ?? actions.restore.error)?.message ?? null}
            onConfirm={confirm}
            onCancel={() => actions.cancel.mutate(key)}
            onRestore={() => actions.restore.mutate(key)}
            editable={x.can_edit || (x.status === "cancelled" && Boolean(detail.data))}
          />
        </div>
      </div>
    </div>
  );
}

function shippingSrc(d: Draft) {
  if (d.shipping.mode === "separate") return "shipping.amount";
  if (d.shipping.mode === "free_over") return "shipping.threshold";
  return "shipping";
}

/** 必須条件は依頼書の順に（DB の JSON はキーの順を保たない）。 */
function orderRequirements(req: Record<string, string>, order: string[] | undefined): [string, string][] {
  const rank = new Map((order ?? []).map((k, i) => [k, i]));
  return Object.entries(req).sort(([a], [b]) => (rank.get(a) ?? 99) - (rank.get(b) ?? 99));
}

// ---- 小さな部品 -----------------------------------------------------------------------

function StatusChip({ status }: { status: Extraction["status"] }) {
  const tone = {
    reading: "bg-sunken text-ink-2",
    review: "bg-accent-soft text-accent-ink",
    active: "bg-pass-soft text-pass-ink",
    cancelled: "bg-sunken text-ink-3",
  }[status];
  return <span className={cx("inline-flex h-6 items-center rounded-full px-2.5 text-xs font-medium", tone)}>{QUOTE_STATUS_LABEL[status]}</span>;
}

function Missing() {
  return <span className="text-ink-3">読み取れていません</span>;
}

function Money({ draft, n }: { draft: Draft; n: number }) {
  return <span className="num">{draft.currency === "USD" ? `US$${formatNumber(n)}` : `${formatNumber(n)}円`}</span>;
}

function ShippingText({ draft }: { draft: Draft }) {
  const s = draft.shipping;
  if (s.mode === "separate") return <>別途 <Money draft={draft} n={s.amount} /></>;
  if (s.mode === "free_over") return <><Money draft={draft} n={s.threshold} /> 以上で無料</>;
  return <>{SHIPPING_LABEL[s.mode]}</>;
}

function DeliveryText({ draft }: { draft: Draft }) {
  const d = draft.delivery;
  if (d.kind === "unspecified") return <span className="text-ink-2">記載なし{d.text ? `（${d.text}）` : ""}</span>;
  return (
    <>
      {formatDateLong(d.date)} <span className="font-normal text-ink-2">{d.kind === "arrival" ? "着荷" : "出荷（着荷は 2 営業日後とみなす）"}</span>
    </>
  );
}

function RequirementText({ draft, value }: { draft: Draft; value: string }) {
  if (value.startsWith("option:")) {
    const o = draft.options.find((x) => x.id === value.slice(7));
    return <>オプション「{o?.name ?? "?"}」で満たす</>;
  }
  const tone = value === "unsatisfiable" ? "text-fail-ink" : value === "unknown" ? "text-warn-ink" : "";
  return <span className={tone}>{REQUIREMENT_LABEL[value] ?? value}</span>;
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="overflow-hidden rounded-xl bg-panel shadow-card">
      <header className="flex items-baseline justify-between gap-3 px-4 pt-3.5 pb-1.5">
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        {note && <span className="text-xs text-ink-3">{note}</span>}
      </header>
      <div>{children}</div>
    </section>
  );
}

function IssueList({ ctx }: { ctx: Ctx }) {
  const list = ctx.ex.issues.filter((i) => i.field !== "document");
  if (list.length === 0) return null;
  return (
    <section aria-label="要確認" className="rounded-xl bg-warn-soft px-4 py-3">
      <h2 className="flex items-center gap-2 text-sm font-semibold text-warn-ink">
        <VerdictGlyph verdict="warn" size={15} />
        原本と見比べてほしい項目が {list.length} 件あります
      </h2>
      <ul className="mt-1.5 space-y-0.5 pl-6 text-sm text-warn-ink">
        {list.map((i, n) => (
          <li key={n}>
            <button type="button" onClick={() => ctx.select(sourceKeyOf(i.field, ctx.ex))} className="text-left underline-offset-2 hover:underline">
              {i.message}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** 「要確認」の項目から、原本で見せる出所の鍵を選ぶ（行全体なら単価など、中身のある方へ）。 */
function sourceKeyOf(field: string, ex: Extraction): string {
  if (ex.sources[field]) return field;
  return Object.keys(ex.sources).find((k) => k.startsWith(`${field}.`) || k.startsWith(`${field}[`)) ?? field;
}

function FieldRow({ ctx, label, value, src, issues = [], editor, compact }: {
  ctx: Ctx;
  label: string;
  value: ReactNode;
  src: string;
  issues?: string[];
  editor?: Editor;
  compact?: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const source = ctx.ex.sources[src];
  const mine = ctx.ex.issues.filter((i) => issues.some((f) => i.field === f || i.field.startsWith(`${f}.`)) || i.field === src);
  const edited = [...ctx.ex.edits].reverse().find((e) => editor && covers(e.path, editor.path.startsWith("requirements") ? editor.path : src));
  const selected = ctx.selected === src;
  const verdict: Verdict | null = mine.length ? "warn" : source?.verified === false ? "warn" : null;

  return (
    <div
      className={cx(
        "group relative border-t border-line px-4 py-2.5 transition-colors duration-150 first:border-t-0",
        compact && "border-t-0",
        selected ? "bg-accent-soft/60" : source && "hover:bg-panel-2",
      )}
    >
      <div className="flex items-start gap-3">
        <button
          type="button"
          disabled={!source}
          onClick={() => ctx.select(src)}
          aria-pressed={selected}
          className="min-w-0 flex-1 text-left disabled:cursor-default"
        >
          <span className="flex items-center gap-1.5 text-xs text-ink-3">
            {verdict && <VerdictGlyph verdict={verdict} size={12} />}
            {label}
          </span>
          {!editing && <span className="mt-0.5 block text-sm font-medium text-ink">{value}</span>}
        </button>
        {ctx.canEdit && editor && !editing && (
          <button
            type="button"
            onClick={() => setEditing(true)}
            aria-label={`${label}を直す`}
            className="press -mr-1.5 grid size-7 shrink-0 place-items-center rounded-md text-ink-3 transition-[opacity,background-color,color] duration-150 group-hover:opacity-100 hover:bg-sunken hover:text-ink focus-visible:opacity-100 [@media(hover:hover)]:opacity-0"
          >
            <PenLine className="size-3.5" />
          </button>
        )}
      </div>
      {editing && editor && <InlineEditor ctx={ctx} editor={editor} label={label} onDone={() => setEditing(false)} />}
      {!compact && source && source.quote && !editing && (
        <p className="mt-1 line-clamp-2 text-xs text-ink-3">
          「{source.quote}」
          {source.verified === false && <span className="text-warn-ink">・原本に同じ文字が見つかりません</span>}
          {source.verified === null && <span>・画像から読み取り</span>}
        </p>
      )}
      {mine.map((i, n) => (
        <p key={n} className="mt-1 text-xs text-warn-ink">
          {i.message}
        </p>
      ))}
      {edited && !editing && (
        <p className="mt-1 text-xs text-ink-3">
          {edited.by}が修正（{formatDateTime(edited.at)}）
        </p>
      )}
    </div>
  );
}

function InlineEditor({ ctx, editor, label, onDone }: { ctx: Ctx; editor: Editor; label: string; onDone: () => void }) {
  if (editor.kind === "shipping" || editor.kind === "delivery") {
    return <PairEditor ctx={ctx} editor={editor} label={label} onDone={onDone} />;
  }
  return <SimpleEditor ctx={ctx} editor={editor} label={label} onDone={onDone} />;
}

const FIELD =
  "h-8 w-full min-w-0 rounded-md border border-line-2 bg-panel px-2 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line";

function EditorButtons({ ctx, onSave, onDone }: { ctx: Ctx; onSave: () => void; onDone: () => void }) {
  return (
    <>
      <Button size="sm" variant="primary" onClick={onSave} disabled={ctx.saving} aria-label="保存">
        {ctx.saving ? <LoaderCircle className="size-3.5 animate-spin" /> : <Check className="size-3.5" />}
      </Button>
      <Button size="sm" variant="ghost" onClick={onDone} aria-label="やめる">
        <X className="size-3.5" />
      </Button>
    </>
  );
}

/** 種類と値を一緒に直す（送料：込み／別途＋金額、納期：着荷／出荷＋日付）。 */
function PairEditor({ ctx, editor, label, onDone }: {
  ctx: Ctx;
  editor: Extract<Editor, { kind: "shipping" | "delivery" }>;
  label: string;
  onDone: () => void;
}) {
  const shipping = editor.kind === "shipping";
  const init = editor.value as Record<string, unknown>;
  const [kind, setKind] = useState(String(shipping ? init.mode : init.kind));
  const [val, setVal] = useState(String(shipping ? (init.amount ?? init.threshold ?? "") : (init.date ?? "")));
  const [err, setErr] = useState<string | null>(null);
  const focusRef = useCallback((el: HTMLSelectElement | null) => el?.focus(), []);
  const kinds = shipping
    ? [["included", "込み"], ["separate", "別途"], ["free_over", "一定額以上で無料"], ["unspecified", "記載なし"]]
    : [["arrival", "着荷日"], ["shipment", "出荷日"], ["unspecified", "記載なし"]];
  const needsValue = kind !== "unspecified" && kind !== "included";
  const save = async () => {
    setErr(null);
    try {
      let value: unknown;
      if (shipping) {
        value = kind === "separate" ? { mode: kind, amount: num(val) } : kind === "free_over" ? { mode: kind, threshold: num(val), amount: 0 } : { mode: kind };
      } else {
        if (needsValue && !/^\d{4}-\d{2}-\d{2}$/.test(val)) throw new Error("日付を入れてください");
        value = kind === "unspecified" ? { kind } : { kind, date: val };
      }
      await ctx.save(editor.path, value);
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存できませんでした");
    }
  };
  return (
    <div className="mt-1.5">
      <div className="flex items-center gap-1.5">
        <select aria-label={`${label}の種類`} value={kind} onChange={(e) => setKind(e.target.value)} ref={focusRef} className={cx(FIELD, "w-36 flex-none")}>
          {kinds.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
        {needsValue && (
          <input
            aria-label={shipping ? (kind === "free_over" ? "送料無料になる金額" : "送料の金額") : "日付"}
            type={shipping ? "text" : "date"}
            inputMode={shipping ? "numeric" : undefined}
            value={val}
            onChange={(e) => setVal(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void save();
              if (e.key === "Escape") onDone();
            }}
            className={cx(FIELD, shipping && "num text-right")}
          />
        )}
        <EditorButtons ctx={ctx} onSave={() => void save()} onDone={onDone} />
      </div>
      {err && <p className="mt-1 text-xs text-fail-ink">{err}</p>}
    </div>
  );
}

function SimpleEditor({ ctx, editor, label, onDone }: {
  ctx: Ctx;
  editor: Exclude<Editor, { kind: "shipping" | "delivery" }>;
  label: string;
  onDone: () => void;
}) {
  const [v, setV] = useState(editor.initial);
  const [err, setErr] = useState<string | null>(null);
  // 「直す」を押したら、そのまま入力できるように入力欄へ移る
  const focusRef = useCallback((el: HTMLInputElement | HTMLSelectElement | null) => el?.focus(), []);
  const submit = async () => {
    setErr(null);
    let value: unknown;
    try {
      value = editor.toValue ? editor.toValue(v) : v || null;
    } catch (e) {
      setErr(e instanceof Error ? e.message : "値を確かめてください");
      return;
    }
    try {
      await ctx.save(editor.path, value);
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存できませんでした");
    }
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape") onDone();
    if (e.key === "Enter" && editor.kind !== "select") void submit();
  };
  const field = FIELD;
  return (
    <div className="mt-1.5">
      <div className="flex items-center gap-1.5">
        {editor.kind === "select" ? (
          <select aria-label={label} value={v} onChange={(e) => setV(e.target.value)} onKeyDown={onKey} ref={focusRef} className={field}>
            {!editor.options.some((o) => o.value === v) && <option value="">選んでください</option>}
            {editor.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        ) : (
          <input
            aria-label={label}
            type={editor.kind === "date" ? "date" : "text"}
            inputMode={editor.kind === "number" ? "numeric" : undefined}
            value={v}
            onChange={(e) => setV(e.target.value)}
            onKeyDown={onKey}
            ref={focusRef}
            className={cx(field, editor.kind === "number" && "num text-right")}
          />
        )}
        <EditorButtons ctx={ctx} onSave={() => void submit()} onDone={onDone} />
      </div>
      {err && <p className="mt-1 text-xs text-fail-ink">{err}</p>}
    </div>
  );
}

function AddLine({ ctx, index }: { ctx: Ctx; index: number }) {
  return (
    <div className="border-t border-line px-4 py-2">
      <button
        type="button"
        onClick={() => void ctx.save(`lines[${index}]`, { description: "", quantity: null, unit: "", unit_price: null, amount: null }).catch(() => {})}
        className="text-xs font-medium text-accent-ink hover:underline"
      >
        明細の行を足す
      </button>
    </div>
  );
}

function RequirementsFill({ ctx, ids }: { ctx: Ctx; ids: string[] }) {
  return (
    <div className="px-4 py-3">
      <button
        type="button"
        onClick={() => void ctx.save("requirements", Object.fromEntries(ids.map((i) => [i, "unknown"]))).catch(() => {})}
        className="text-xs font-medium text-accent-ink hover:underline"
      >
        必須条件を 1 つずつ確かめる
      </button>
    </div>
  );
}

// ---- 下の欄：いまの値で比較に入れたらどうなるか、と確定 ----------------------------------------

function Footer({ ex, busy, saveError, actionError, onConfirm, onCancel, onRestore, editable }: {
  ex: Extraction;
  busy: boolean;
  saveError: string | null;
  actionError: string | null;
  onConfirm: () => Promise<void>;
  onCancel: () => void;
  onRestore: () => void;
  editable: boolean;
}) {
  const p = ex.preview;
  return (
    <section
      aria-label="比較に入れたときの結果"
      className="rounded-xl bg-panel p-4 shadow-card lg:sticky lg:bottom-3 lg:z-10 lg:bg-panel/95 lg:shadow-lift lg:ring-1 lg:ring-line lg:backdrop-blur-md"
    >
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <div>
          <div className="text-xs text-ink-3">総調達コスト（この値で比較に入れたとき）</div>
          <div className="num text-xl font-semibold text-ink">
            {p.ready ? (p.total != null ? `${formatNumber(p.total)}円` : "確定できない項目があります") : "—"}
          </div>
          {p.ready && p.arrival && <div className="num text-xs text-ink-2">着荷 {formatDateLong(p.arrival)}</div>}
          {!p.ready && p.reason && <div className="text-xs text-ink-2">{p.reason}</div>}
        </div>
        {editable && (
          <div className="flex items-center gap-2">
            {ex.status === "cancelled" ? (
              <Button onClick={onRestore} disabled={busy}>
                <RotateCcw className="size-3.5" />
                元に戻す
              </Button>
            ) : (
              <>
                <Button variant="ghost" onClick={onCancel} disabled={busy}>
                  取り消す
                </Button>
                {ex.status === "review" && (
                  <Button variant="primary" onClick={() => void onConfirm().catch(() => {})} disabled={busy || !p.ready}>
                    {busy && <LoaderCircle className="size-4 animate-spin" />}
                    確定して比較に入れる
                  </Button>
                )}
              </>
            )}
          </div>
        )}
      </div>
      {p.ready && p.findings.length > 0 && (
        <ul className="mt-3 space-y-1 border-t border-line pt-3">
          {p.findings.map((f) => (
            <li key={f.rule_id} className="flex items-start gap-2 text-xs text-ink-2">
              <VerdictGlyph verdict={f.result as Verdict} size={13} className="mt-px" />
              {f.message}
            </li>
          ))}
        </ul>
      )}
      {(saveError || actionError) && <p role="alert" className="mt-2 text-xs text-fail-ink">{saveError ?? actionError}</p>}
    </section>
  );
}
