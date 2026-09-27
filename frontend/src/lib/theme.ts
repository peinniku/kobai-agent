import { useSyncExternalStore } from "react";

export type Theme = "light" | "dark";
const KEY = "kobai.theme";

function current(): Theme {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

const listeners = new Set<() => void>();

export function setTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", t === "dark" ? "#090B10" : "#E8EBF0");
  try {
    localStorage.setItem(KEY, t);
  } catch {
    /* 保存できなくても、このページの間は切り替わる */
  }
  for (const l of listeners) l();
}

export function useTheme(): [Theme, (t: Theme) => void] {
  const theme = useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    current,
    () => "light" as Theme,
  );
  return [theme, setTheme];
}
