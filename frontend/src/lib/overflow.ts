import { type RefObject, useEffect, useState } from "react";

/** 横に送れる先がまだあるか（右端を薄くして続きを示すのに使う） */
export function useMoreToRight(ref: RefObject<HTMLElement | null>, deps: unknown[] = []): boolean {
  const [more, setMore] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setMore(el.scrollLeft + el.clientWidth < el.scrollWidth - 2);
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    el.addEventListener("scroll", update, { passive: true });
    return () => {
      ro.disconnect();
      el.removeEventListener("scroll", update);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return more;
}

export const FADE_RIGHT = "[mask-image:linear-gradient(to_right,black_calc(100%-40px),transparent)]";
