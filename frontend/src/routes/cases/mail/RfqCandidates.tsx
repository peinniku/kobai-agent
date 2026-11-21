import { Check, Clock3, Languages, X } from "lucide-react";
import { Panel } from "@/components/ui/Panel";
import { cx } from "@/lib/cx";
import { formatDateShort, formatNumber } from "@/lib/format";
import { useToday } from "@/lib/today";
import type { Rfq } from "./useRfq";

/** 見積の依頼先：第 6 条で絞った候補から選ぶ。第 7 条の必要社数と、第 10 条の注記を添える。 */
export function RfqCandidates({ r, onClose }: { r: Rfq; onClose?: () => void }) {
  const today = useToday();
  const late = (x: { due_on: string; answered_at?: string | null; declined: boolean }) => !x.answered_at && !x.declined && x.due_on < today;
  const st = r.state;
  if (!st) return null;
  const canPick = st.can_send;
  const requestedRows = new Map(st.requests.map((x) => [x.supplier_code, x]));
  const quotedOnly = st.candidates.filter((c) => c.quoted && !requestedRows.has(c.code)).length;
  const total = r.selection.length + st.requests.length + quotedOnly;
  const nobodyLeft = st.candidates.every((c) => c.quoted || requestedRows.has(c.code));
  const short = total < st.needed;

  return (
    <Panel
      title={onClose ? "仕入先を追加して依頼" : "見積の依頼先"}
      meta={`取引中で「${st.category_name}」を扱う ${st.candidates.length} 社`}
      flush
      action={
        onClose ? (
          <button type="button" onClick={onClose} className="press inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-ink-2 hover:bg-sunken hover:text-ink">
            <X className="size-3.5" aria-hidden />
            閉じる
          </button>
        ) : canPick &&
        (!st.requests.length || r.selection.length > 0) && (
          <label className="flex items-center gap-2 text-xs text-ink-2">
            回答期限
            {/* 端末の言語に左右されないよう、日付は日本語の表記で見せる。押すと日付を選べる（下に透明の日付欄） */}
            <span className="relative inline-flex h-8 items-center rounded-md border border-line-2 bg-panel px-2.5 text-sm text-ink focus-within:border-accent focus-within:ring-2 focus-within:ring-accent-line">
              <span className="num">{formatDateShort(r.due)}</span>
              <input
                type="date"
                aria-label="回答期限"
                value={r.due}
                onChange={(e) => e.target.value && r.setDue(e.target.value)}
                onClick={(e) => (e.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.()}
                className="absolute inset-0 cursor-pointer opacity-0"
              />
            </span>
          </label>
        )
      }
    >
      <p className="mx-5 mb-3 flex flex-wrap items-baseline gap-x-2 text-sm text-ink-2">
        <span>
          見込額 <span className="num font-semibold text-ink">{formatNumber(st.estimate)}円</span>
          ：規程では <b className="font-semibold text-ink">{st.needed} 社以上</b>の見積が要ります
        </span>
        <span className={cx("num ml-auto text-xs font-medium", short ? "text-warn-ink" : "text-pass-ink")}>
          {quotedOnly ? `見積あり ${quotedOnly} 社` : ""}
          {quotedOnly && (st.requests.length || r.selection.length) ? "・" : ""}
          {st.requests.length ? `依頼済み ${st.requests.length} 社` : ""}
          {st.requests.length && r.selection.length ? "・" : ""}
          {r.selection.length ? `選択 ${r.selection.length} 社` : ""}
          {short && `（あと ${st.needed - total} 社）`}
        </span>
      </p>
      {onClose && nobodyLeft && (
        <p className="mx-5 mb-3 rounded-lg bg-sunken px-3.5 py-2.5 text-sm text-ink-2">
          「{st.category_name}」を扱う取引先には、すべて依頼済みか見積が届いています。ほかに依頼できる仕入先はありません。
        </p>
      )}
      <ul className="divide-y divide-line border-t border-line">
        {st.candidates.map((c) => {
          const req = requestedRows.get(c.code);
          const on = r.selection.includes(c.code);
          const isQuoted = c.quoted && !req; // 依頼メール以外の経路で、すでに見積が届いている
          return (
            <li key={c.code}>
              <label
                className={cx(
                  "flex items-start gap-3 px-5 py-3 transition-colors duration-150",
                  req || isQuoted ? "cursor-default" : canPick ? "cursor-pointer hover:bg-panel-2" : "cursor-default",
                  on && "bg-accent-soft/50",
                )}
              >
                {isQuoted ? (
                  <span aria-hidden className="mt-0.5 grid size-4 shrink-0 place-items-center rounded-full bg-pass text-on-accent">
                    <Check className="size-2.5" strokeWidth={3} />
                  </span>
                ) : req ? (
                  <span aria-hidden className={cx("mt-0.5 grid size-4 shrink-0 place-items-center rounded-full", req.answered_at ? "bg-pass text-on-accent" : "bg-sunken text-ink-3")}>
                    {req.answered_at ? <Check className="size-2.5" strokeWidth={3} /> : <Clock3 className="size-2.5" strokeWidth={2.5} />}
                  </span>
                ) : (
                  <input
                    type="checkbox"
                    checked={on}
                    disabled={!canPick}
                    onChange={() => r.toggle(c.code)}
                    aria-label={`${c.name}に依頼する`}
                    className="mt-0.5 size-4 shrink-0 accent-[var(--accent)]"
                  />
                )}
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                    <span className="text-sm font-medium text-ink">{c.name}</span>
                    {c.language === "en" && (
                      <span className="inline-flex items-center gap-1 rounded bg-sunken px-1.5 py-px text-2xs text-ink-2">
                        <Languages className="size-3" aria-hidden />
                        英語で依頼
                      </span>
                    )}
                  </span>
                  <span className="mt-0.5 block text-xs text-ink-3">
                    評価 {c.rank}・納期遵守率 <span className="num">{c.on_time_rate}%</span>・{c.contact_name}
                  </span>
                  {c.note && !req && <span className="mt-1 block text-xs leading-[18px] text-warn-ink">{c.note}</span>}
                </span>
                {isQuoted && <span className="shrink-0 text-xs font-medium text-pass-ink">見積あり</span>}
                {req && (
                  <span className="num shrink-0 text-right text-xs">
                    <span className={cx("block font-medium", req.declined ? "text-ink-3" : req.answered_at ? "text-pass-ink" : late(req) ? "text-warn-ink" : "text-ink-2")}>
                      {req.declined ? "辞退" : req.answered_at ? "見積が届きました" : late(req) ? "期限切れ" : req.reminded ? "催促済み・回答待ち" : "回答待ち"}
                    </span>
                    <span className={late(req) ? "text-warn-ink" : "text-ink-3"}>
                      {req.answered_at ? formatDateShort(req.answered_at.slice(0, 10)) : `期限 ${formatDateShort(req.due_on)}`}
                    </span>
                  </span>
                )}
              </label>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
