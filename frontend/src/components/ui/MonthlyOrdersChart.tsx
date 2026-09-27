import { useEffect, useRef, useState } from "react";

export type MonthPoint = { month: string; orders: number; on_time: number; delivered: number };

const H = 150;
const PAD_L = 28;
const PAD_B = 22;

/** 幅に合わせて描く（viewBox の縮尺に任せると、広い面で左右が空き、文字も伸び縮みする） */
function useWidth<T extends HTMLElement>(fallback: number) {
  const ref = useRef<T>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => e && setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

/**
 * 月別の発注件数（着荷済みのうち期限内／遅延、未着）。積み上げ棒。
 * 色だけに頼らないよう、遅延は斜線も付ける。凡例あり、表は読み上げ用に併記。
 */
export function MonthlyOrdersChart({ data }: { data: MonthPoint[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const [ref, W] = useWidth<HTMLDivElement>(480);
  const SLOT = (W - PAD_L) / Math.max(1, data.length);
  const BAR = Math.min(28, Math.max(10, SLOT * 0.56));
  const GAP = SLOT - BAR;
  const max = Math.max(1, ...data.map((d) => d.orders));
  const step = max <= 10 ? 5 : max <= 20 ? 10 : 20;
  const top = Math.ceil(max / step) * step;
  const y = (v: number) => (H - PAD_B) * (1 - v / top) + 4;
  const h = (v: number) => ((H - PAD_B) * v) / top;
  const cur = hover !== null ? data[hover] : null;

  return (
    <figure className="relative">
      <div className="mb-2 flex items-center gap-4 text-xs text-ink-2">
        <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-ink-2" />期限内</span>
        <span className="flex items-center gap-1.5">
          <svg width="10" height="10" aria-hidden><rect width="10" height="10" rx="2" fill="url(#late-hatch)" /></svg>
          遅延
        </span>
        <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm border border-line-2" />未着</span>
      </div>
      <div ref={ref}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block" role="img" aria-label="月別の発注件数">
        <defs>
          <pattern id="late-hatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="4" height="4" fill="var(--fail)" />
            <line x1="0" y1="0" x2="0" y2="4" stroke="var(--panel)" strokeWidth="1.2" strokeOpacity="0.55" />
          </pattern>
        </defs>
        {[0, top / 2, top].map((v) => (
          <g key={v}>
            <line x1={PAD_L} x2={W} y1={y(v)} y2={y(v)} stroke="var(--line)" strokeWidth={v === 0 ? 1 : 0.5} />
            <text x={PAD_L - 6} y={y(v) + 4} textAnchor="end" fontSize="11" fill="var(--ink-3)" className="num">
              {v}
            </text>
          </g>
        ))}
        {data.map((d, i) => {
          const x = PAD_L + GAP / 2 + i * (BAR + GAP);
          const late = d.delivered - d.on_time;
          const pending = d.orders - d.delivered;
          // 下から 期限内 → 遅延 → 未着
          const segs = [
            { v: d.on_time, fill: "var(--ink-2)" },
            { v: late, fill: "url(#late-hatch)" },
            { v: pending, fill: "none", stroke: "var(--line-2)" },
          ].filter((s) => s.v > 0);
          let acc = 0;
          return (
            <g key={d.month} opacity={hover === null || hover === i ? 1 : 0.45}>
              <g className="grow-y" style={{ animationDelay: `${i * 30}ms` }}>
              {segs.map((s, j) => {
                const y0 = y(acc + s.v);
                const hh = Math.max(0, h(s.v) - (j > 0 ? 2 : 0)); // 下の段との間に 2px
                acc += s.v;
                return (
                  <rect
                    key={j}
                    x={x}
                    y={y0}
                    width={BAR}
                    height={hh}
                    rx={j === segs.length - 1 ? 3 : 0}
                    fill={s.fill}
                    stroke={s.stroke}
                    strokeDasharray={s.stroke ? "2 2" : undefined}
                  />
                );
              })}
              </g>
              {(SLOT >= 30 || i % 2 === data.length % 2) && <text x={x + BAR / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--ink-3)" className="num">
                {Number(d.month.slice(5))}月
              </text>}
              {/* 当たり判定は棒より広く */}
              <rect
                x={x - GAP / 2}
                y={0}
                width={BAR + GAP}
                height={H}
                fill="transparent"
                onMouseEnter={() => setHover(i)}
                onMouseLeave={() => setHover(null)}
              />
            </g>
          );
        })}
      </svg>
      </div>
      {cur && hover !== null && (
        <div
          className="pointer-events-none absolute top-6 z-10 rounded-md border border-line bg-panel px-3 py-2 text-xs shadow-pop"
          style={{ left: `clamp(0px, calc(${((PAD_L + hover * (BAR + GAP)) / W) * 100}% - 40px), calc(100% - 150px))` }}
        >
          <div className="mb-1 font-medium text-ink">{cur.month.replace("-", "年")}月</div>
          <div className="num grid grid-cols-[auto_auto] gap-x-3 text-ink-2">
            <span>発注</span><span className="text-right text-ink">{cur.orders}件</span>
            <span>期限内</span><span className="text-right text-ink">{cur.on_time}件</span>
            <span>遅延</span><span className="text-right text-ink">{cur.delivered - cur.on_time}件</span>
            <span>未着</span><span className="text-right text-ink">{cur.orders - cur.delivered}件</span>
          </div>
        </div>
      )}
      <table className="sr-only">
        <caption>月別の発注件数</caption>
        <thead><tr><th>月</th><th>発注</th><th>期限内</th><th>遅延</th><th>未着</th></tr></thead>
        <tbody>
          {data.map((d) => (
            <tr key={d.month}><td>{d.month}</td><td>{d.orders}</td><td>{d.on_time}</td><td>{d.delivered - d.on_time}</td><td>{d.orders - d.delivered}</td></tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
