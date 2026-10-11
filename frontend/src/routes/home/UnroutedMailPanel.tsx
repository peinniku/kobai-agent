import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowRight, CheckCircle2, ChevronDown, MailQuestion, Paperclip } from "lucide-react";
import { useState } from "react";
import { api, type Schemas, unwrap } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Panel } from "@/components/ui/Panel";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";
import { formatAgo } from "@/components/shell/Notifications";
import { isOpen } from "../cases/common";

type Mail = Schemas["MailOut"];

/**
 * 購買担当：どの案件か分からなかったメール（docs/m5_mail.md §4）。
 * 案件を選んで入れる。入れた後は、その場で「どこに入ったか」と案件への道を見せる。
 */
export function UnroutedMailPanel() {
  const mails = useQuery(q.unroutedMail());
  const [done, setDone] = useState<{ id: number; case_no: string; as_quote: boolean }[]>([]);
  const list = mails.data ?? [];
  if (!list.length && !done.length) return null;
  return (
    <Panel
      title="振り分け待ちのメール"
      meta={list.length ? `${list.length} 件・どの案件のメールか選んでください` : undefined}
      flush
    >
      <ul>
        {done.map((d) => (
          <li key={`done-${d.id}`} className="appear flex items-center gap-3 border-t border-line px-5 py-3 first:border-t-0">
            <CheckCircle2 className="size-4 shrink-0 text-pass-ink" aria-hidden />
            <span className="min-w-0 flex-1 text-sm text-ink">
              {d.case_no} に入れました{d.as_quote ? "。添付を見積として読み取っています" : ""}
            </span>
            <Link to="/cases/$caseNo" params={{ caseNo: d.case_no }} className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-accent-ink hover:underline">
              案件を開く
              <ArrowRight className="size-3.5" aria-hidden />
            </Link>
          </li>
        ))}
        {list.map((m) => (
          <MailRow key={m.id} m={m} onDone={(case_no, as_quote) => setDone((x) => [{ id: m.id, case_no, as_quote }, ...x])} />
        ))}
      </ul>
    </Panel>
  );
}

function MailRow({ m, onDone }: { m: Mail; onDone: (caseNo: string, asQuote: boolean) => void }) {
  const qc = useQueryClient();
  const cases = useQuery(q.cases());
  const [open, setOpen] = useState(false);
  const [caseNo, setCaseNo] = useState("");
  const [asQuote, setAsQuote] = useState(m.attachments.length > 0);
  const assign = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/mail/{mail_id}/assign", { params: { path: { mail_id: m.id } }, body: { case_no: caseNo, as_quote: asQuote } })),
    onSuccess: () => {
      onDone(caseNo, asQuote);
      void qc.invalidateQueries({ queryKey: ["cases"] });
      void qc.invalidateQueries({ queryKey: ["case", caseNo] });
    },
  });
  const options = (cases.data ?? []).filter((c) => isOpen(c.status));

  return (
    <li className="border-t border-line first:border-t-0">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-start gap-3 px-5 py-3 text-left transition-colors duration-150 hover:bg-panel-2">
        <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-lg bg-warn-soft text-warn-ink">
          <MailQuestion className="size-4" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2 text-xs text-ink-3">
            <span className="truncate">{m.supplier_name ?? m.from_addr}</span>
            {m.at && <span className="num shrink-0">{formatAgo(m.at)}</span>}
          </span>
          <span className="block truncate text-sm font-medium text-ink">{m.subject || "（件名なし）"}</span>
          {m.attachments.length > 0 && (
            <span className="mt-0.5 inline-flex items-center gap-1 text-xs text-ink-2">
              <Paperclip className="size-3" aria-hidden />
              添付 {m.attachments.length} 件
            </span>
          )}
        </span>
        <ChevronDown className={cx("mt-2 size-4 shrink-0 text-ink-3 transition-transform duration-200", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <div className="space-y-3 px-5 pb-4">
          <pre className="max-h-40 overflow-y-auto rounded-lg bg-panel-2 px-3.5 py-2.5 font-sans text-xs leading-5 whitespace-pre-wrap text-ink-2">{m.body}</pre>
          <div className="flex flex-wrap items-end gap-3">
            <label className="min-w-0 flex-1 basis-64">
              <span className="text-xs text-ink-3">入れる案件</span>
              <select
                value={caseNo}
                onChange={(e) => setCaseNo(e.target.value)}
                className="mt-1 h-9 w-full rounded-lg border border-line-2 bg-panel px-2.5 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
              >
                <option value="">案件を選んでください</option>
                {options.map((c) => (
                  <option key={c.case_no} value={c.case_no}>
                    {c.case_no}　{c.title}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex h-9 items-center gap-2 text-sm text-ink-2">
              <input type="checkbox" checked={asQuote} onChange={(e) => setAsQuote(e.target.checked)} className="size-4 accent-[var(--accent)]" />
              見積として読み取る
            </label>
            <Button variant="primary" size="sm" disabled={!caseNo || assign.isPending} onClick={() => assign.mutate()}>
              この案件に入れる
            </Button>
          </div>
          {assign.error && <p role="alert" className="text-sm text-fail-ink">{assign.error.message}</p>}
        </div>
      )}
    </li>
  );
}
