import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Hand, LoaderCircle, Paperclip, Send, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useCrumbs } from "@/components/shell/crumbs";
import { Button } from "@/components/ui/Button";
import { PageTitle, Panel } from "@/components/ui/Panel";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";
import { tokenStore } from "@/api/client";

/** 仕入先シミュレータの API（購買の API とは別のプロセス、/sim/api）。 */
type Item = {
  id: number;
  received_at: string;
  supplier: string;
  supplier_name: string;
  case_no: string | null;
  kind: string;
  subject: string;
  body: string;
  status: "scheduled" | "waiting" | "replied" | "declined";
  reply_at: string | null;
  seconds_left: number | null;
  reply_note: string;
  replied_at: string | null;
  by: string | null;
};
type SimState = {
  delay_seconds: number;
  suppliers: { code: string; name: string; contact_name: string; format: string; mode: "auto" | "manual" }[];
  scenarios: { case_no: string; title: string; current: string; options: { name: string; replies: { supplier: string; supplier_name: string; text: string }[] }[] }[];
  items: Item[];
};
type Draft = { subject: string; body: string; attachments: string[]; note: string };

async function sim<T>(path: string, init?: RequestInit): Promise<T> {
  const t = tokenStore.get();
  const r = await fetch(`/sim/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(t ? { Authorization: `Bearer ${t}` } : {}) },
  });
  if (!r.ok) {
    let message = r.status === 502 || r.status === 504 ? "シミュレータが起動していません（make sim）" : `失敗しました（${r.status}）`;
    try {
      const j = await r.json();
      if (typeof j?.detail === "string") message = j.detail;
    } catch {
      /* JSON でない */
    }
    throw new Error(message);
  }
  return (await r.json()) as T;
}

const KIND: Record<string, string> = { rfq: "見積依頼", inquiry: "照会", other: "その他" };
const shortName = (n: string) => n.replace(/(株式会社|合同会社|有限会社)/g, "").trim();
const SCENARIO_LABEL: Record<string, string> = { default: "既定", shipping_flips: "送料が高い", late_delivery: "納期が遅い" };

export function SimulatorPage() {
  useCrumbs(["仕入先シミュレータ"], "仕入先シミュレータ");
  const qc = useQueryClient();
  const state = useQuery({
    queryKey: ["simulator"],
    queryFn: () => sim<SimState>("/state"),
    // 自動返信の残り秒数を見せるため、待ちがあるあいだは毎秒
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.status === "scheduled") ? 1000 : 3000),
  });
  const set = (s: SimState) => qc.setQueryData(["simulator"], s);
  const act = useMutation({
    mutationFn: ({ path, method = "POST", body }: { path: string; method?: string; body?: unknown }) =>
      sim<SimState>(path, { method, body: body ? JSON.stringify(body) : undefined }),
    onSuccess: set,
  });

  if (state.isPending) return <Skeleton className="h-96 w-full rounded-xl" />;
  if (state.isError) return <ErrorState error={state.error} onRetry={() => state.refetch()} />;
  const st = state.data;
  const pending = st.items.filter((i) => i.status === "scheduled" || i.status === "waiting");
  const done = st.items.filter((i) => i.status === "replied" || i.status === "declined");

  return (
    <div>
      <PageTitle
        title="仕入先シミュレータ"
        meta={<span>実在の仕入先の代わりに、見積依頼と照会に返信します。メールは手元の Mailpit の中だけでやり取りします。</span>}
        actions={
          done.length > 0 && (
            <Button variant="ghost" size="sm" onClick={() => act.mutate({ path: "/reset" })}>
              <Trash2 className="size-3.5" />
              記録を消す
            </Button>
          )
        }
      />
      {act.error && <p role="alert" className="mb-4 text-sm text-fail-ink">{act.error.message}</p>}
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-5">
          <Panel title="返信待ち" meta={pending.length ? `${pending.length} 件` : undefined} flush>
            {pending.length ? (
              <ul className="divide-y divide-line border-t border-line">
                {pending.map((i) => (
                  <PendingItem key={i.id} item={i} delay={st.delay_seconds} act={act.mutate} busy={act.isPending} />
                ))}
              </ul>
            ) : (
              <div className="px-5 pb-4">
                <EmptyState title="届いている依頼・照会はありません">
                  購買担当が案件から見積依頼や照会を送ると、ここに届きます。自動の仕入先は {st.delay_seconds} 秒後に返信し、その間なら止めて手で返せます。
                </EmptyState>
              </div>
            )}
          </Panel>
          {done.length > 0 && (
            <Panel title="返信済み" flush>
              <ul className="divide-y divide-line border-t border-line">
                {done.map((i) => (
                  <li key={i.id} className="flex items-start gap-3 px-5 py-3">
                    <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", i.status === "declined" ? "bg-ink-3" : "bg-pass")} aria-hidden />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-baseline gap-x-2">
                        <span className="text-sm font-medium text-ink">{shortName(i.supplier_name)}</span>
                        <span className="text-xs text-ink-3">
                          {KIND[i.kind]}・{i.case_no}
                        </span>
                        <span className="num ml-auto text-xs text-ink-3">{i.replied_at ? formatDateTime(i.replied_at) : ""}</span>
                      </div>
                      <p className="mt-0.5 truncate text-sm text-ink-2">
                        {i.status === "declined" ? "辞退しました" : i.reply_note}
                        <span className="ml-2 text-xs text-ink-3">{i.by === "auto" ? "自動" : "手動"}</span>
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
        </div>

        <div className="space-y-5">
          <Panel title="誰が返すか" meta="仕入先ごと" flush>
            <ul className="divide-y divide-line border-t border-line">
              {st.suppliers.map((s) => (
                <li key={s.code} className="flex items-center gap-3 px-5 py-2.5">
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm text-ink">{shortName(s.name)}</div>
                    <div className="text-xs text-ink-3">{s.contact_name}</div>
                  </div>
                  <Segmented
                    label={`${s.name}の返信`}
                    value={s.mode}
                    onChange={(mode) => act.mutate({ path: `/suppliers/${s.code}`, method: "PUT", body: { mode } })}
                    options={[
                      { value: "auto", label: "自動" },
                      { value: "manual", label: "手動" },
                    ]}
                  />
                </li>
              ))}
            </ul>
          </Panel>
          {st.scenarios.map((c) => (
            <Panel key={c.case_no} title="照会に何と答えるか" meta={`${c.case_no} ${c.title}`}>
              <div role="radiogroup" aria-label={`${c.case_no}のシナリオ`} className="space-y-2">
                {c.options.map((o) => (
                  <label
                    key={o.name}
                    className={cx(
                      "block cursor-pointer rounded-lg px-3.5 py-2.5 ring-1 transition-colors duration-150",
                      c.current === o.name ? "bg-accent-soft ring-accent-line" : "ring-line hover:bg-panel-2",
                    )}
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="radio"
                        name={`scenario-${c.case_no}`}
                        checked={c.current === o.name}
                        onChange={() => act.mutate({ path: `/scenarios/${c.case_no}`, method: "PUT", body: { name: o.name } })}
                        className="size-4 accent-[var(--accent)]"
                      />
                      <span className="text-sm font-medium text-ink">{SCENARIO_LABEL[o.name] ?? o.name}</span>
                    </span>
                    <ul className="mt-1.5 space-y-0.5 pl-6 text-xs leading-5 text-ink-2">
                      {o.replies.map((r) => (
                        <li key={r.supplier}>
                          <span className="text-ink-3">{shortName(r.supplier_name)}：</span>
                          {r.text}
                        </li>
                      ))}
                    </ul>
                  </label>
                ))}
              </div>
            </Panel>
          ))}
        </div>
      </div>
    </div>
  );
}

type Act = (a: { path: string; method?: string; body?: unknown }) => void;

function PendingItem({ item, delay, act, busy }: { item: Item; delay: number; act: Act; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const scheduled = item.status === "scheduled";
  return (
    <li className="px-5 py-3.5">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-64">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <span className="text-sm font-semibold text-ink">{shortName(item.supplier_name)}</span>
            <span className="rounded bg-sunken px-1.5 py-px text-2xs text-ink-2">{KIND[item.kind]}</span>
            <span className="text-xs text-ink-3">{item.case_no}</span>
            <span className="num ml-auto text-xs text-ink-3">{formatDateTime(item.received_at)}</span>
          </div>
          <p className="mt-0.5 truncate text-sm text-ink-2">{item.subject}</p>
        </div>
      </div>
      {scheduled ? (
        <div className="mt-2.5 flex flex-wrap items-center gap-3">
          <Countdown left={item.seconds_left ?? 0} total={delay} />
          <Button size="sm" variant="secondary" onClick={() => act({ path: `/items/${item.id}/hold` })} disabled={busy}>
            <Hand className="size-3.5" />
            止めて手で返す
          </Button>
        </div>
      ) : open ? (
        <Composer item={item} act={act} busy={busy} onClose={() => setOpen(false)} />
      ) : (
        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <span className="text-xs text-warn-ink">手で返すのを待っています</span>
          <Button size="sm" variant="primary" className="ml-auto" onClick={() => setOpen(true)}>
            返信を書く
          </Button>
          {item.kind === "rfq" && (
            <Button size="sm" variant="ghost" onClick={() => act({ path: `/items/${item.id}/decline` })} disabled={busy}>
              辞退する
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

/** 自動返信までの残り。帯は 1 秒ごとの値の間を線形に縮める。 */
function Countdown({ left, total }: { left: number; total: number }) {
  const pct = total ? Math.max(0, Math.min(1, left / total)) : 0;
  return (
    <div className="flex min-w-48 flex-1 items-center gap-2.5">
      <div className="h-1 flex-1 overflow-hidden rounded-full bg-sunken">
        <div className="h-full origin-left rounded-full bg-accent transition-transform duration-1000 ease-linear" style={{ transform: `scaleX(${pct})` }} />
      </div>
      <span className="num shrink-0 text-xs text-ink-2">あと {left} 秒で自動返信</span>
    </div>
  );
}

function Composer({ item, act, busy, onClose }: { item: Item; act: Act; busy: boolean; onClose: () => void }) {
  const draft = useQuery({ queryKey: ["simulator", "draft", item.id], queryFn: () => sim<Draft>(`/items/${item.id}/draft`), staleTime: Number.POSITIVE_INFINITY });
  const [body, setBody] = useState<string | null>(null);
  const [attach, setAttach] = useState(true);
  const text = body ?? draft.data?.body ?? "";
  return (
    <div className="mt-3 space-y-2.5 rounded-lg bg-panel-2 p-3.5 ring-1 ring-line">
      <details className="text-xs text-ink-3">
        <summary className="cursor-pointer select-none">届いたメールを見る</summary>
        <pre className="mt-2 max-h-48 overflow-y-auto font-sans text-xs leading-5 whitespace-pre-wrap text-ink-2">{item.body}</pre>
      </details>
      {draft.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : (
        <textarea
          aria-label="返信の本文"
          value={text}
          onChange={(e) => setBody(e.target.value)}
          rows={10}
          className="w-full resize-y rounded-lg border border-line-2 bg-panel px-3 py-2 text-sm leading-6 text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
        />
      )}
      {draft.data?.attachments.length ? (
        <label className="flex items-center gap-2 text-sm text-ink-2">
          <input type="checkbox" checked={attach} onChange={(e) => setAttach(e.target.checked)} className="size-4 accent-[var(--accent)]" />
          <Paperclip className="size-3.5" aria-hidden />
          見積書を添付（{draft.data.attachments.join("、")}）
        </label>
      ) : null}
      <div className="flex flex-wrap justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={onClose}>
          <X className="size-3.5" />
          閉じる
        </Button>
        <Button
          size="sm"
          variant="primary"
          disabled={busy || !text.trim()}
          onClick={() => act({ path: `/items/${item.id}/reply`, body: { body: text, attach_quote: attach } })}
        >
          {busy ? <LoaderCircle className="size-3.5 animate-spin" /> : <Send className="size-3.5" />}
          送る
        </Button>
      </div>
    </div>
  );
}
