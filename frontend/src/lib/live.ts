import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useEffect, useSyncExternalStore } from "react";
import { type Schemas, tokenStore } from "@/api/client";

/**
 * 画面の自動更新（docs/m6_operations.md §3）。/api/stream を 1 本だけ読み、
 * 案件の出来事が来たら関係する問い合わせだけを取り直す。自分あての通知はベルとトーストへ。
 * つながっていないあいだは、各画面のポーリングに任せる（isLive() が false）。
 */

export type CaseEvent = { id: number; case_no: string; type: string; actor_id: number | null; at: string | null };
export type Notice = Schemas["NotificationOut"];

// ---- つながっているか（ポーリングに戻すかの判断に使う）----------------------------------

let live = false;
const listeners = new Set<() => void>();
function setLive(v: boolean) {
  if (live === v) return;
  live = v;
  listeners.forEach((l) => l());
}
export const isLive = () => live;
export function useLive(): boolean {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => live,
  );
}

// ---- 出来事 → 取り直す問い合わせ ------------------------------------------------------

/** 出来事の種類ごとに、案件の中で取り直すもの。一覧・ホームはいつも取り直す。 */
const SCOPES: [RegExp, string[]][] = [
  [/^quote\./, ["quotes", "evaluation", "inquiries"]],
  [/^(mail|rfq)\./, ["mails", "rfq", "quotes"]],
  [/^inquiry\./, ["inquiries", "evaluation", "mails"]],
  [/^(application|approval|selection)\./, ["application", "evaluation"]],
];

export function invalidateFor(qc: QueryClient, e: CaseEvent, me: number | null) {
  void qc.invalidateQueries({ queryKey: ["cases"] });
  void qc.invalidateQueries({ queryKey: ["case", e.case_no], exact: true });
  if (/^(application|approval)\./.test(e.type)) void qc.invalidateQueries({ queryKey: ["approvals"] });
  // 自分の申請書の操作は、その場で画面を更新済み（書いている途中の本文を取り直さない）
  if (e.actor_id === me && /^(application|selection)\./.test(e.type)) return;
  for (const [re, keys] of SCOPES) {
    if (re.test(e.type)) for (const k of keys) void qc.invalidateQueries({ queryKey: ["case", e.case_no, k] });
  }
}

// ---- SSE を読む ----------------------------------------------------------------------

type Handlers = { onCase: (e: CaseEvent) => void; onNotice: (n: Notice) => void };

function parseBlock(block: string): { event: string; id: string | null; data: string } {
  let event = "message";
  let id: string | null = null;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue;
    const i = line.indexOf(":");
    const field = i < 0 ? line : line.slice(0, i);
    const value = i < 0 ? "" : line.slice(i + 1).replace(/^ /, "");
    if (field === "event") event = value;
    else if (field === "id") id = value;
    else if (field === "data") data.push(value);
  }
  return { event, id, data: data.join("\n") };
}

const BACKOFF = [1000, 2000, 5000, 10000];

async function readStream(h: Handlers, signal: AbortSignal, lastId: { v: string | null }): Promise<"auth" | "closed"> {
  const t = tokenStore.get();
  if (!t) return "auth";
  const r = await fetch("/api/stream", {
    headers: { Authorization: `Bearer ${t}`, ...(lastId.v ? { "Last-Event-ID": lastId.v } : {}) },
    signal,
  });
  if (r.status === 401) return "auth";
  if (!r.ok || !r.body) throw new Error(String(r.status));
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return "closed";
    buf += decoder.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const m = parseBlock(block);
      if (m.event === "hello") setLive(true);
      else if (m.event === "case") {
        if (m.id) lastId.v = m.id;
        h.onCase(JSON.parse(m.data) as CaseEvent);
      } else if (m.event === "notification") h.onNotice(JSON.parse(m.data) as Notice);
    }
  }
}

/** ログイン中は 1 本の SSE を張り続ける（AppShell で 1 回だけ使う）。 */
export function useLiveStream(me: number | null, onNotice: (n: Notice) => void) {
  const qc = useQueryClient();
  useEffect(() => {
    if (me === null) return;
    const ctl = new AbortController();
    const lastId = { v: null as string | null };
    let attempt = 0;
    void (async () => {
      while (!ctl.signal.aborted) {
        try {
          const end = await readStream(
            {
              onCase: (e) => invalidateFor(qc, e, me),
              onNotice: (n) => {
                qc.setQueryData<Schemas["NotificationsOut"]>(["notifications"], (old) =>
                  old ? { items: [n, ...old.items.filter((x) => x.id !== n.id)].slice(0, 50), unread: old.unread + (n.read ? 0 : 1) } : old,
                );
                // 案件に結びつかない通知（振り分け待ちのメールなど）でもホームを新しくする
                void qc.invalidateQueries({ queryKey: ["cases", "home"] });
                onNotice(n);
              },
            },
            ctl.signal,
            lastId,
          );
          attempt = 0;
          if (end === "auth") break;
        } catch {
          /* 切れた：下で待ってつなぎ直す */
        }
        const wasLive = isLive();
        setLive(false);
        if (ctl.signal.aborted) break;
        // 切れていたあいだの変化を拾う（出来事は Last-Event-ID で送り直されるが、通知は数だけ取り直す）
        void qc.invalidateQueries({ queryKey: ["notifications"] });
        // 切れた直後に一度取り直す：各画面のポーリング（つながっていないときだけ動く）がここから効き始める
        if (wasLive) void qc.invalidateQueries({ queryKey: ["case"] });
        await new Promise((r) => setTimeout(r, BACKOFF[Math.min(attempt++, BACKOFF.length - 1)]));
      }
    })();
    return () => {
      ctl.abort();
      setLive(false);
    };
  }, [me, qc, onNotice]);
}
