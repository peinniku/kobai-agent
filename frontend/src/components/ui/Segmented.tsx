import { useLayoutEffect, useRef, useState } from "react";
import { cx } from "@/lib/cx";

/**
 * 2〜4 択の切り替え。選択中の下地が選んだ項目へ滑る（transform のみ）。
 * キーボードでは ← → で移動できる（radiogroup）。
 */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
  className,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string }[];
  label: string;
  className?: string;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [thumb, setThumb] = useState<{ x: number; w: number } | null>(null);

  useLayoutEffect(() => {
    const el = refs.current[value];
    if (el) setThumb({ x: el.offsetLeft, w: el.offsetWidth });
  }, [value]);

  function move(dir: 1 | -1) {
    const i = options.findIndex((o) => o.value === value);
    const next = options[(i + dir + options.length) % options.length]!;
    onChange(next.value);
    refs.current[next.value]?.focus();
  }

  return (
    <div
      role="radiogroup"
      tabIndex={-1}
      aria-label={label}
      className={cx("relative inline-flex rounded-lg bg-sunken p-0.5", className)}
      onKeyDown={(e) => {
        if (e.key === "ArrowRight") move(1);
        if (e.key === "ArrowLeft") move(-1);
      }}
    >
      {thumb && (
        <span
          aria-hidden
          className="absolute top-0.5 bottom-0.5 left-0 rounded-md bg-panel shadow-lift transition-[transform,width] duration-200 ease-[var(--ease-out)]"
          style={{ width: thumb.w, transform: `translateX(${thumb.x}px)` }}
        />
      )}
      {options.map((o) => (
        <button
          key={o.value}
          ref={(el) => {
            refs.current[o.value] = el;
          }}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          tabIndex={o.value === value ? 0 : -1}
          onClick={() => onChange(o.value)}
          className={cx(
            "relative z-10 h-7 rounded-md px-3 text-xs font-medium whitespace-nowrap transition-colors duration-150",
            o.value === value ? "text-ink" : "text-ink-3 hover:text-ink-2",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
