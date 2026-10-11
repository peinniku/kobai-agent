import { useEffect, useRef } from "react";
import { tokenStore } from "@/api/client";

/**
 * 作業時間の実測（docs/m7_evaluation.md §5）。案件の画面で「操作していた時間」だけを数える：
 * タブが前にあり、直近 30 秒以内にキー・クリック・スクロールがあった秒。
 * 工程は、最後に操作した場所（data-work-phase の付いた領域）で決める。中身（入力した文字など）は送らない。
 */
export type WorkPhase = "rfq" | "read" | "compare" | "write";

const IDLE_MS = 30_000;
const FLUSH_MS = 15_000;

function send(caseNo: string, acc: Record<string, number>, keepalive = false) {
  const items = Object.entries(acc)
    .filter(([, s]) => s > 0)
    .map(([phase, seconds]) => ({ case_no: caseNo, phase, seconds: Math.min(120, seconds) }));
  for (const k of Object.keys(acc)) acc[k] = 0;
  if (!items.length) return;
  const t = tokenStore.get();
  void fetch("/api/work-time", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(t ? { Authorization: `Bearer ${t}` } : {}) },
    body: JSON.stringify({ items }),
    keepalive,
  }).catch(() => {
    /* 測れなくても作業は止めない */
  });
}

export function useWorkTimer(caseNo: string | null, fallback: WorkPhase, enabled: boolean) {
  const phase = useRef<WorkPhase>(fallback);
  const fallbackRef = useRef(fallback);
  useEffect(() => {
    fallbackRef.current = fallback;
  }, [fallback]);

  useEffect(() => {
    if (!enabled || !caseNo) return;
    const acc: Record<string, number> = {};
    let last = Date.now();
    const onActive = (e: Event) => {
      last = Date.now();
      const el = e.target instanceof Element ? e.target.closest<HTMLElement>("[data-work-phase]") : null;
      phase.current = (el?.dataset.workPhase as WorkPhase | undefined) ?? fallbackRef.current;
    };
    const events = ["pointerdown", "keydown", "wheel", "focusin"] as const;
    for (const ev of events) window.addEventListener(ev, onActive, { capture: true, passive: true });
    const onScroll = () => (last = Date.now());
    window.addEventListener("scroll", onScroll, { passive: true, capture: true });
    const tick = window.setInterval(() => {
      if (document.visibilityState === "visible" && Date.now() - last < IDLE_MS) {
        acc[phase.current] = (acc[phase.current] ?? 0) + 1;
      }
    }, 1000);
    const flush = window.setInterval(() => send(caseNo, acc), FLUSH_MS);
    const onHide = () => {
      if (document.visibilityState === "hidden") send(caseNo, acc, true);
    };
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("pagehide", onHide);
    return () => {
      for (const ev of events) window.removeEventListener(ev, onActive, { capture: true });
      window.removeEventListener("scroll", onScroll, { capture: true });
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("pagehide", onHide);
      window.clearInterval(tick);
      window.clearInterval(flush);
      send(caseNo, acc, true);
    };
  }, [caseNo, enabled]);
}
