import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useRouterState } from "@tanstack/react-router";
import { Bell, CheckCheck } from "lucide-react";
import { Popover } from "radix-ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { api, type Schemas, unwrap } from "@/api/client";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";
import type { Notice } from "@/lib/live";

type List = Schemas["NotificationsOut"];

const TONE_DOT: Record<string, string> = {
  action: "bg-accent",
  warn: "bg-warn",
  done: "bg-pass",
  info: "bg-line-2",
};

/** 「たった今」「12 分前」「3 時間前」、それより前は日時。 */
export function formatAgo(iso: string, now = Date.now()): string {
  const s = Math.max(0, (now - Date.parse(iso)) / 1000);
  if (s < 60) return "たった今";
  if (s < 3600) return `${Math.floor(s / 60)} 分前`;
  if (s < 86400) return `${Math.floor(s / 3600)} 時間前`;
  return formatDateTime(iso);
}

export function useNotifications() {
  return useQuery({
    queryKey: ["notifications"],
    queryFn: async () => unwrap(await api.GET("/api/notifications")),
    staleTime: 30_000,
  });
}

function useMarkRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (ids: number[] | null) => unwrap(await api.POST("/api/notifications/read", { body: { ids } })),
    onMutate: (ids) => {
      // すぐに既読に見せる（失敗したら取り直す）
      qc.setQueryData<List>(["notifications"], (old) => {
        if (!old) return old;
        const hit = (n: Notice) => ids === null || ids.includes(n.id);
        const items = old.items.map((n) => (hit(n) ? { ...n, read: true } : n));
        return { items, unread: items.filter((n) => !n.read).length };
      });
    },
    onSuccess: (data) => qc.setQueryData(["notifications"], data),
    onError: () => void qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
}

/** 上のバーのベル：未読の数と、押すと通知の一覧。 */
export function NotificationBell() {
  const list = useNotifications();
  const read = useMarkRead();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const unread = list.data?.unread ?? 0;
  const items = list.data?.items ?? [];

  const go = (n: Notice) => {
    if (!n.read) read.mutate([n.id]);
    setOpen(false);
    if (n.case_no) void navigate({ to: "/cases/$caseNo", params: { caseNo: n.case_no } });
  };

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button
          type="button"
          aria-label={unread ? `通知 ${unread} 件（未読）` : "通知"}
          className="press relative grid size-9 place-items-center rounded-lg text-ink-2 transition-colors duration-150 hover:bg-sunken hover:text-ink data-[state=open]:bg-sunken data-[state=open]:text-ink"
        >
          <Bell className="size-[18px]" />
          {unread > 0 && (
            <span className="num absolute top-1 right-1 grid h-4 min-w-4 place-items-center rounded-full bg-accent px-1 text-[10px] leading-none font-semibold text-on-accent ring-2 ring-bg">
              {unread > 9 ? "9+" : unread}
            </span>
          )}
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          sideOffset={6}
          collisionPadding={12}
          className="pop z-50 flex max-h-[min(70dvh,560px)] w-[min(380px,calc(100vw-24px))] flex-col overflow-hidden rounded-xl border border-line bg-panel shadow-pop"
        >
          <div className="flex items-center gap-2 border-b border-line px-4 py-2.5">
            <h2 className="text-sm font-semibold text-ink">通知</h2>
            {unread > 0 && <span className="text-xs text-ink-3">未読 {unread} 件</span>}
            {unread > 0 && (
              <button
                type="button"
                onClick={() => read.mutate(null)}
                className="ml-auto inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-xs font-medium text-accent-ink hover:bg-accent-soft"
              >
                <CheckCheck className="size-3.5" aria-hidden />
                すべて既読
              </button>
            )}
          </div>
          {items.length === 0 ? (
            <div className="px-6 py-10 text-center">
              <Bell className="mx-auto size-5 text-ink-3" aria-hidden />
              <p className="mt-2 text-sm text-ink-2">新しい通知はありません</p>
              <p className="mt-1 text-xs text-ink-3">見積の到着や承認の依頼があると、ここに届きます。</p>
            </div>
          ) : (
            <ul className="min-h-0 flex-1 overflow-y-auto overscroll-contain py-1">
              {items.map((n) => (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => go(n)}
                    aria-label={`${n.text}${n.case_title ? `（${n.case_title}）` : ""}`}
                    className={cx("flex w-full gap-3 px-4 py-2.5 text-left transition-colors duration-150 hover:bg-panel-2", !n.read && "bg-accent-soft/40")}
                  >
                    <span aria-hidden className={cx("mt-1.5 size-2 shrink-0 rounded-full", n.read ? "bg-line-2" : TONE_DOT[n.tone] ?? "bg-accent")} />
                    <span className="min-w-0 flex-1">
                      <span className={cx("line-clamp-2 text-sm", n.read ? "text-ink-2" : "font-medium text-ink")}>{n.text}</span>
                      <span className="mt-0.5 flex gap-1.5 text-xs text-ink-3">
                        {n.case_title && <span className="min-w-0 truncate">{n.case_title}</span>}
                        <span className="num shrink-0">{formatAgo(n.created_at)}</span>
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** その案件の画面を見ているなら、画面そのものが変わるのでトーストは出さない種類。 */
const SHOWN_IN_PLACE = /^(quote\.|inquiry\.|mail\.|rfq\.)/;

/** 届いた通知をトーストにする（AppShell の SSE から呼ぶ）。 */
export function useNoticeToast() {
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const where = useRef(pathname);
  const read = useMarkRead();
  const readRef = useRef(read);
  const byCase = useRef(new Map<string, Set<string | number>>()); // 案件 → その案件のトースト
  useEffect(() => {
    where.current = pathname;
    readRef.current = read;
  });
  // その案件の画面を開いたら、その案件のトーストは役目を終えたので消す
  useEffect(() => {
    const no = pathname.match(/^\/cases\/(REQ-[\d-]+)/)?.[1];
    if (!no) return;
    byCase.current.get(no)?.forEach((t) => toast.dismiss(t));
    byCase.current.delete(no);
  }, [pathname]);

  const groups = useRef(new Map<string, { count: number; at: number }>());

  return useCallback(
    (n: Notice) => {
      const here = n.case_no && where.current.startsWith(`/cases/${n.case_no}`);
      if (here && SHOWN_IN_PLACE.test(n.kind)) return;
      // 同じ案件の見積の読み取りが続けて届いたら、1 つのトーストにまとめる
      let text = n.text;
      let id = `n-${n.id}`;
      if (n.kind === "quote.read" && n.tone === "action" && n.case_no) {
        id = `read-${n.case_no}`;
        const g = groups.current.get(id);
        const count = g && Date.now() - g.at < 15_000 ? g.count + 1 : 1;
        groups.current.set(id, { count, at: Date.now() });
        if (count > 1) text = `見積 ${count} 件を読み取りました。値を確かめてください`;
      }
      toast.custom(
        (id) => (
          <div className="toast-card flex w-[min(360px,calc(100vw-24px))] items-start gap-3 rounded-xl border border-line bg-panel px-4 py-3 shadow-pop">
            <span aria-hidden className={cx("mt-1.5 size-2 shrink-0 rounded-full", TONE_DOT[n.tone] ?? "bg-accent")} />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-ink">{text}</p>
              {n.case_no && (
                <p className="mt-0.5 truncate text-xs text-ink-3">
                  <span className="font-mono">{n.case_no}</span>
                  {n.case_title && `・${n.case_title}`}
                </p>
              )}
            </div>
            {n.case_no && !here && (
              <button
                type="button"
                onClick={() => {
                  toast.dismiss(id);
                  readRef.current.mutate([n.id]);
                  void navigate({ to: "/cases/$caseNo", params: { caseNo: n.case_no! } });
                }}
                className="press shrink-0 rounded-md px-2 py-1 text-xs font-semibold text-accent-ink hover:bg-accent-soft"
              >
                開く
              </button>
            )}
          </div>
        ),
        { id, duration: n.tone === "action" || n.tone === "warn" ? 8000 : 5000 },
      );
      if (n.case_no) byCase.current.set(n.case_no, (byCase.current.get(n.case_no) ?? new Set()).add(id));
    },
    [navigate],
  );
}
