import { ArrowDownLeft, ArrowUpRight, ChevronDown, Inbox, Languages, Paperclip } from "lucide-react";
import { useRef, useState } from "react";
import { FADE_RIGHT, useMoreToRight } from "@/lib/overflow";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";
import type { Mail } from "./useRfq";

const shortName = (n: string) => n.replace(/(株式会社|合同会社|有限会社)/g, "").trim();

const KIND: Record<string, string> = { rfq: "見積依頼", inquiry: "照会", quote: "見積", answer: "照会の回答", other: "" };

/** 送る前のメール（見積依頼・照会で共通）。key は宛先ごとのタブの鍵。 */
export type ComposerDraft = { key: string; supplier_name: string; to_name: string; to_addr: string; subject: string; body: string; language: string; edited?: boolean };
export type Composer = {
  title: string;
  drafts: ComposerDraft[];
  reviewing: boolean;
  edit: (key: string, patch: { subject?: string; body?: string }) => void;
  error: string | null;
  warning?: (d: ComposerDraft) => string | null;
};

/** 右のパネル（メール）：送る前のメール（宛先ごと、直せる）か、送ったメールと返信の流れ。 */
export function MailPane({ mails, composer, header, canSend = false }: { mails: Mail[]; composer: Composer | null; header?: React.ReactNode; canSend?: boolean }) {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex min-h-11 items-center gap-2 border-b border-line px-4 py-2">
        {header ?? <h2 className="text-sm font-semibold text-ink">{composer ? composer.title : "メール"}</h2>}
        {composer && <span className="text-xs text-ink-3">{composer.drafts.length} 通・送る前に直せます</span>}
      </header>
      {/* 下書きの確認と、送ったメールの流れを入れ替えるときは、ふわりと差し替える */}
      <div key={composer ? "compose" : "thread"} className="reveal flex min-h-0 flex-1 flex-col">
        {composer ? <Drafts c={composer} /> : <Thread mails={mails} canSend={canSend} />}
      </div>
    </div>
  );
}

function Drafts({ c }: { c: Composer }) {
  const drafts = c.drafts;
  const [picked, setPicked] = useState<string | null>(null);
  const cur = drafts.find((d) => d.key === picked) ?? drafts[0];
  const tabs = useRef<HTMLDivElement>(null);
  const more = useMoreToRight(tabs, [drafts.length]);
  if (c.reviewing && !drafts.length) return <p className="flex items-center gap-2 p-6 text-sm text-ink-2"><span className="size-1.5 animate-pulse rounded-full bg-accent" aria-hidden />下書きを作っています…</p>;
  if (!cur) return <p className="p-6 text-sm text-ink-2">左で宛先を選んでください。</p>;
  const warning = c.warning?.(cur);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={tabs} role="tablist" aria-label="宛先" className={cx("flex gap-1 overflow-x-auto border-b border-line px-3 pt-2", more && FADE_RIGHT)}>
        {drafts.map((d) => {
          const on = d.key === cur.key;
          return (
            <button
              key={d.key}
              role="tab"
              type="button"
              aria-selected={on}
              onClick={() => setPicked(d.key)}
              className={cx(
                "-mb-px inline-flex h-9 shrink-0 items-center gap-1.5 border-b-2 px-2.5 text-sm transition-colors duration-150",
                on ? "border-accent font-medium text-ink" : "border-transparent text-ink-2 hover:text-ink",
              )}
            >
              {shortName(d.supplier_name)}
              {d.language === "en" && <Languages className="size-3.5 text-ink-3" aria-label="英語" />}
              {d.edited && <span aria-label="直しました" className="size-1.5 rounded-full bg-accent" />}
            </button>
          );
        })}
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto overscroll-contain px-4 py-4">
        <dl className="grid grid-cols-[3.5rem_minmax(0,1fr)] items-baseline gap-x-3 gap-y-1 text-sm">
          <dt className="text-xs text-ink-3">宛先</dt>
          <dd className="truncate text-ink">
            {cur.to_name} <span className="text-ink-3">&lt;{cur.to_addr}&gt;</span>
          </dd>
        </dl>
        <label className="block">
          <span className="text-xs text-ink-3">件名</span>
          <input
            value={cur.subject}
            onChange={(e) => c.edit(cur.key, { subject: e.target.value })}
            className="mt-1 h-9 w-full rounded-lg border border-line-2 bg-panel px-3 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
          />
        </label>
        <label className="flex min-h-0 flex-1 flex-col">
          <span className="text-xs text-ink-3">本文</span>
          <textarea
            value={cur.body}
            onChange={(e) => c.edit(cur.key, { body: e.target.value })}
            spellCheck={false}
            className="mt-1 min-h-[22rem] w-full flex-1 resize-none rounded-lg border border-line-2 bg-panel px-3 py-2.5 text-sm leading-6 text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
          />
        </label>
        {warning && <p className="rounded-md bg-warn-soft px-3 py-2 text-xs leading-5 text-warn-ink">{warning}</p>}
        {c.error && <p role="alert" className="text-sm text-fail-ink">{c.error}</p>}
      </div>
    </div>
  );
}

function Thread({ mails, canSend }: { mails: Mail[]; canSend: boolean }) {
  if (!mails.length) {
    return (
      <div className="grid flex-1 place-items-center px-8 text-center">
        <div>
          <Inbox className="mx-auto size-6 text-ink-3" aria-hidden />
          <p className="mt-3 text-sm text-ink-2">まだメールはありません。</p>
          <p className="mt-1 text-xs leading-5 text-ink-3">
            {canSend ? "依頼先を選んで、下のバーの「依頼メールを確かめる」を押すと、ここに下書きが出ます。" : "購買担当が見積を依頼すると、送ったメールと仕入先の返信がここに並びます。"}
          </p>
        </div>
      </div>
    );
  }
  return (
    <ol className="min-h-0 flex-1 space-y-2.5 overflow-y-auto overscroll-contain px-4 py-4">
      {[...mails].reverse().map((m) => (
        <MailCard key={m.id} m={m} />
      ))}
    </ol>
  );
}

function MailCard({ m }: { m: Mail }) {
  const [open, setOpen] = useState(false);
  const out = m.direction === "out";
  const who = m.supplier_name ? shortName(m.supplier_name) : m.from_addr;
  return (
    <li className="rounded-lg bg-panel-2 ring-1 ring-line">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-start gap-2.5 px-3.5 py-2.5 text-left">
        <span aria-hidden className={cx("mt-0.5 grid size-5 shrink-0 place-items-center rounded-full", out ? "bg-sunken text-ink-2" : "bg-accent-soft text-accent-ink")}>
          {out ? <ArrowUpRight className="size-3" /> : <ArrowDownLeft className="size-3" />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2">
            <span className="truncate text-sm font-medium text-ink">{out ? `${who}へ` : `${who}から`}</span>
            {KIND[m.kind] && <span className="shrink-0 text-2xs text-ink-3">{KIND[m.kind]}</span>}
            <span className="num ml-auto shrink-0 text-2xs text-ink-3">{m.at ? formatDateTime(m.at) : ""}</span>
          </span>
          <span className="mt-0.5 block truncate text-xs text-ink-2">{m.subject}</span>
          {m.attachments.length > 0 && (
            <span className="mt-1 flex flex-wrap gap-1.5">
              {m.attachments.map((a, i) => (
                <span key={i} className="inline-flex items-center gap-1 rounded bg-panel px-1.5 py-px text-2xs text-ink-2 ring-1 ring-line">
                  <Paperclip className="size-3" aria-hidden />
                  {String(a.filename ?? "添付")}
                  {a.quote ? <span className="text-ink-3">→ {String(a.quote)}</span> : null}
                </span>
              ))}
            </span>
          )}
        </span>
        <ChevronDown className={cx("mt-1 size-3.5 shrink-0 text-ink-3 transition-transform duration-200", open && "rotate-180")} aria-hidden />
      </button>
      {open && <pre className="border-t border-line px-3.5 py-3 font-sans text-sm leading-6 whitespace-pre-wrap text-ink">{m.body}</pre>}
    </li>
  );
}
