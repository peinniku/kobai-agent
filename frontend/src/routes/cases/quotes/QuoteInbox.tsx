import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  ChevronRight,
  FileImage,
  FileSpreadsheet,
  FileText,
  Globe,
  LoaderCircle,
  Mail,
  Sheet,
  Upload,
  type LucideIcon,
} from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { Panel } from "@/components/ui/Panel";
import { ErrorState, RowsSkeleton } from "@/components/ui/States";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";
import { q } from "@/lib/queries";
import { useQuoteActions } from "./actions";
import { type QuoteRow, QUOTE_STATUS_LABEL, formatLabel } from "./model";

const ICON: Record<string, LucideIcon> = {
  xlsx: FileSpreadsheet,
  csv: Sheet,
  pdf: FileText,
  docx: FileText,
  scan_pdf: FileImage,
  image: FileImage,
  eml: Mail,
  html: Globe,
};

const ACCEPT = ".xlsx,.pdf,.jpg,.jpeg,.png,.csv,.docx,.html,.htm,.eml";

/**
 * 案件に届いた見積の原本。原本を入れると裏で読み取り、確認待ちになったら確認画面へ進める。
 * compact：比較が済んだ案件では、原本の一覧を控えめに見せる。
 */
export function QuoteInbox({ caseNo, canEdit, action }: { caseNo: string; canEdit: boolean; action?: React.ReactNode }) {
  const quotes = useQuery(q.quotes(caseNo));
  const { upload } = useQuoteActions(caseNo);
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);

  const send = (files: FileList | null) => {
    const list = Array.from(files ?? []);
    if (list.length) upload.mutate(list);
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    if (canEdit) send(e.dataTransfer.files);
  };

  const rows = quotes.data ?? [];
  const waiting = rows.filter((r) => r.status === "review").length;
  const reading = rows.filter((r) => r.status === "reading").length;

  return (
    <Panel
      title="見積の原本"
      meta={
        rows.length > 0 &&
        [`${rows.filter((r) => r.status !== "cancelled").length} 通`, reading && `読み取り中 ${reading}`, waiting && `確認待ち ${waiting}`]
          .filter(Boolean)
          .join("・")
      }
      flush
      action={action}
      className={cx("transition-shadow duration-200", over && "ring-2 ring-accent-line")}
    >
      <div
        onDragOver={(e) => {
          if (!canEdit) return;
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        {quotes.isPending ? (
          <RowsSkeleton rows={2} />
        ) : quotes.isError ? (
          <ErrorState error={quotes.error} onRetry={() => quotes.refetch()} />
        ) : (
          rows.length > 0 && (
            <ul className="appear">
              {rows.map((r) => (
                <QuoteRowItem key={r.key} caseNo={caseNo} row={r} />
              ))}
            </ul>
          )
        )}

        {canEdit && (
          <div className={cx("px-5 pt-2 pb-3.5", rows.length > 0 && "border-t border-line")}>
            <button
              type="button"
              onClick={() => input.current?.click()}
              className={cx(
                "press flex w-full items-center gap-3 rounded-lg border border-dashed px-4 py-3 text-left transition-[background-color,border-color] duration-150",
                over ? "border-accent bg-accent-soft" : "border-line-2 hover:border-ink-3/50 hover:bg-panel-2",
              )}
            >
              <span className="grid size-8 shrink-0 place-items-center rounded-md bg-sunken text-ink-2">
                {upload.isPending ? <LoaderCircle className="size-4 animate-spin" /> : <Upload className="size-4" />}
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-medium text-ink">
                  {over ? "ここで離すと取り込みます" : "原本をドロップ、またはクリックして選ぶ"}
                </span>
                <span className="block text-xs text-ink-3">
                  Excel・PDF・スキャン画像・メール・Word・CSV・Web 見積（1 通 10 MB まで、まとめて入れられます）
                </span>
              </span>
            </button>
            <input
              ref={input}
              type="file"
              multiple
              accept={ACCEPT}
              className="sr-only"
              tabIndex={-1}
              onChange={(e) => {
                send(e.target.files);
                e.target.value = "";
              }}
            />
            {upload.isError && (
              <p role="alert" className="mt-2 flex items-center gap-1.5 text-xs text-fail-ink">
                <VerdictGlyph verdict="fail" size={13} />
                {upload.error.message}
              </p>
            )}
          </div>
        )}
        {!canEdit && rows.length === 0 && !quotes.isPending && (
          <p className="px-5 pb-4 text-sm text-ink-3">見積の原本はまだ届いていません。</p>
        )}
      </div>
    </Panel>
  );
}

function QuoteRowItem({ caseNo, row: r }: { caseNo: string; row: QuoteRow }) {
  const Icon = ICON[r.format ?? ""] ?? FileText;
  const reading = r.status === "reading";
  const body = (
    <>
      <span
        className={cx(
          "grid size-8 shrink-0 place-items-center rounded-md",
          r.status === "cancelled" ? "bg-sunken text-ink-3" : "bg-accent-soft text-accent-ink",
        )}
      >
        <Icon className="size-4" aria-hidden />
      </span>
      <span className="min-w-0 flex-1">
        <span className={cx("block truncate text-sm font-medium", r.status === "cancelled" ? "text-ink-3 line-through" : "text-ink")}>
          {r.supplier_name ?? (reading ? "読み取り中…" : "仕入先を確認してください")}
          {r.supplier_name && reading && <span className="ml-2 text-xs font-normal text-ink-3">読み取り中…</span>}
        </span>
        <span className="num block truncate text-xs text-ink-3">
          {formatLabel(r.format, r.filename)}・{r.filename}・{formatDateTime(r.received_at)}
        </span>
      </span>
      <StatusText row={r} />
      {!reading && (
        <ChevronRight className="size-4 shrink-0 text-ink-3 transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden />
      )}
    </>
  );
  const cls = "group flex items-center gap-3 px-5 py-3 transition-colors duration-150";
  return (
    <li className="border-t border-line first:border-t-0">
      {reading ? (
        <div className={cls} aria-busy="true">
          {body}
        </div>
      ) : (
        <Link to="/cases/$caseNo/quotes/$key" params={{ caseNo, key: r.key }} className={cx(cls, "hover:bg-panel-2")}>
          {body}
        </Link>
      )}
    </li>
  );
}

function StatusText({ row: r }: { row: QuoteRow }) {
  if (r.status === "reading") {
    return (
      <span className="inline-flex shrink-0 items-center gap-1.5 text-xs text-ink-2">
        <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
        読み取り中
      </span>
    );
  }
  if (r.status === "review") {
    const needs = r.issues > 0 || r.error;
    return (
      <span
        className={cx(
          "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium",
          needs ? "bg-warn-soft text-warn-ink" : "bg-accent-soft text-accent-ink",
        )}
      >
        {needs && <VerdictGlyph verdict="warn" size={12} />}
        {r.error ? "手で入力" : r.issues > 0 ? `要確認 ${r.issues}` : "確認待ち"}
      </span>
    );
  }
  return <span className="shrink-0 text-xs text-ink-3">{QUOTE_STATUS_LABEL[r.status]}</span>;
}
