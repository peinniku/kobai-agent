import { useSyncExternalStore } from "react";

/** メディアクエリに合っているか（画面の幅が変わると追う） */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const m = window.matchMedia(query);
      m.addEventListener("change", onChange);
      return () => m.removeEventListener("change", onChange);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

/** 広げた申請書（目次・本文・根拠の 3 列）を置ける幅か。Tailwind の lg と同じ */
export const WIDE_QUERY = "(min-width: 1024px)";
