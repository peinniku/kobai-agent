import { cx } from "@/lib/cx";
import { formatDateShort, parseDate } from "@/lib/format";
import type { Evaluation } from "./model";

const W = 340;
const H = 260;
const PAD = { l: 44, r: 12, t: 28, b: 34 };
const LABEL_PX = 11; // ラベル 1 文字あたりの幅（概算）

/**
 * コストと納期の位置関係。右上ほど不利（高い・遅い）。
 * 予算（横線）と希望納期（縦線）を越えた範囲を薄く塗る。数字は表でも読めるので、ここは位置関係だけ。
 */
/** 図を描けるか（着荷日の分かる見積が 2 社以上） */
export const canChart = (ev: Evaluation) => ev.quotes.filter((q) => q.arrival).length >= 2;

export function TradeoffChart({ ev, className }: { ev: Evaluation; className?: string }) {
  const pts = ev.quotes
    .filter((q) => q.arrival)
    .map((q) => ({
      q,
      x: parseDate(q.arrival!).getTime(),
      y: q.total ?? q.total_lower_bound,
    }));
  if (pts.length < 2) return null;

  const desired = parseDate(ev.desired_date).getTime();
  const xs = [...pts.map((p) => p.x), desired];
  const ys = [...pts.map((p) => p.y), ev.budget_amount];
  const day = 86_400_000;
  const x0 = Math.min(...xs) - 2 * day;
  const x1 = Math.max(...xs) + 2 * day;
  const yPad = (Math.max(...ys) - Math.min(...ys)) * 0.18 || Math.max(...ys) * 0.05;
  const y0 = Math.min(...ys) - yPad;
  const y1 = Math.max(...ys) + yPad;
  const sx = (x: number) => PAD.l + ((x - x0) / (x1 - x0)) * (W - PAD.l - PAD.r);
  const sy = (y: number) => PAD.t + (1 - (y - y0) / (y1 - y0)) * (H - PAD.t - PAD.b);
  const man = (y: number) => `${Math.round(y / 10_000).toLocaleString()}万`;
  // 社名は法人格だけ外して、途中で切らない
  const short = (name: string) => name.replace(/(株式会社|合同会社|有限会社)/g, "").trim();
  const delivery = ev.recommendation.priority === "delivery";
  // ラベルは推薦から順に、重ならない場所（右・左・上・下）へ置く
  const labels = placeLabels(
    pts.map(({ q, x, y }) => ({
      id: q.id,
      cx: sx(x),
      cy: sy(y),
      w: short(q.supplier.name).length * LABEL_PX,
      first: q.status === "recommended",
    })),
    { l: PAD.l, r: W - PAD.r, t: PAD.t, b: H - PAD.b },
  );

  return (
    <figure className={cx("relative", className)} aria-label="コストと納期の位置関係">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="見積ごとの総調達コストと着荷日">
        {/* 予算超過・納期遅れの範囲 */}
        <rect x={PAD.l} y={PAD.t} width={W - PAD.l - PAD.r} height={Math.max(0, sy(ev.budget_amount) - PAD.t)} fill="var(--fail-soft)" opacity="0.7" />
        <rect x={sx(desired)} y={PAD.t} width={Math.max(0, W - PAD.r - sx(desired))} height={H - PAD.t - PAD.b} fill="var(--fail-soft)" opacity="0.7" />
        <line x1={PAD.l} x2={W - PAD.r} y1={sy(ev.budget_amount)} y2={sy(ev.budget_amount)} stroke="var(--fail)" strokeDasharray="3 3" strokeWidth="1" />
        <line x1={sx(desired)} x2={sx(desired)} y1={PAD.t} y2={H - PAD.b} stroke="var(--fail)" strokeDasharray="3 3" strokeWidth="1" />
        <text x={PAD.l + 3} y={sy(ev.budget_amount) - 4} fontSize="11" fill="var(--fail-ink)">予算 {man(ev.budget_amount)}</text>
        <text x={sx(desired) + 3} y={PAD.t - 6} fontSize="11" fill="var(--fail-ink)" textAnchor={sx(desired) > W - 60 ? "end" : "start"}>希望納期</text>
        {/* 軸 */}
        <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} stroke="var(--line-2)" />
        <line x1={PAD.l} x2={PAD.l} y1={PAD.t} y2={H - PAD.b} stroke="var(--line-2)" />
        <text x={PAD.l - 6} y={sy(y1 - yPad) + 3} fontSize="11" fill="var(--ink-3)" textAnchor="end" className="num">{man(y1 - yPad)}</text>
        <text x={PAD.l - 6} y={sy(y0 + yPad) + 3} fontSize="11" fill="var(--ink-3)" textAnchor="end" className="num">{man(y0 + yPad)}</text>
        {[Math.min(...pts.map((p) => p.x)), desired].map((t) => (
          <text key={t} x={sx(t)} y={H - PAD.b + 14} fontSize="11" fill="var(--ink-3)" textAnchor="middle" className="num">
            {formatDateShort(new Date(t).toISOString()).split("（")[0]}
          </text>
        ))}
        <text
          x={W - PAD.r}
          y={H - 3}
          fontSize="11"
          fontWeight={delivery ? 700 : 400}
          fill={delivery ? "var(--accent-ink)" : "var(--ink-3)"}
          textAnchor="end"
        >
          {delivery ? "着荷日（優先）→ 遅い" : "着荷日 → 遅い"}
        </text>
        <text x={4} y={PAD.t - 6} fontSize="11" fontWeight={delivery ? 400 : 700} fill={delivery ? "var(--ink-3)" : "var(--accent-ink)"}>
          {delivery ? "↑ 総調達コスト" : "↑ 総調達コスト（優先）"}
        </text>
        {/* 見積 */}
        {pts.map(({ q, x, y }, i) => {
          const cx_ = sx(x);
          const cy_ = sy(y);
          const rec = q.status === "recommended";
          const excluded = q.status === "excluded";
          const waiting = q.status === "waiting";
          const label = labels.get(q.id)!;
          return (
            <g key={q.id}>
              {rec && <circle className="ring-once" cx={cx_} cy={cy_} r="11" fill="var(--accent)" opacity="0.16" />}
              <circle
                className="dot-in"
                style={{ animationDelay: `${120 + i * 70}ms` }}
                cx={cx_}
                cy={cy_}
                r={rec ? 6 : 5}
                fill={rec ? "var(--accent)" : excluded || waiting ? "var(--panel)" : "var(--ink-2)"}
                stroke={rec ? "var(--panel)" : excluded ? "var(--fail)" : waiting ? "var(--info)" : "var(--panel)"}
                strokeWidth={excluded || waiting ? 2 : 1.5}
                strokeDasharray={waiting ? "2 1.5" : undefined}
              />
              <text
                className="fade-in"
                style={{ animationDelay: `${220 + i * 70}ms` }}
                x={label.x}
                y={label.y}
                fontSize="11"
                fontWeight={rec ? 700 : 500}
                fill={rec ? "var(--accent-ink)" : excluded ? "var(--fail-ink)" : "var(--ink-2)"}
                textAnchor={label.anchor}
              >
                {short(q.supplier.name)}
              </text>
            </g>
          );
        })}
      </svg>
    </figure>
  );
}

type Box = { x0: number; y0: number; x1: number; y1: number };
export type LabelSpot = { x: number; y: number; anchor: "start" | "end" | "middle" };

const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));

/**
 * 点のラベルの置き場所。推薦を先に、右・左・上・下の順で、枠の中に収まり、
 * 置いたラベルや他の点と重ならない場所を選ぶ。どこも重なるなら、重なりが一番小さい場所。
 */
export function placeLabels(
  points: { id: string; cx: number; cy: number; w: number; first?: boolean }[],
  bounds: { l: number; r: number; t: number; b: number },
): Map<string, LabelSpot> {
  const dots: Box[] = points.map((p) => ({ x0: p.cx - 7, y0: p.cy - 7, x1: p.cx + 7, y1: p.cy + 7 }));
  const placed: Box[] = [];
  const out = new Map<string, LabelSpot>();
  const order = [...points].sort((a, b) => Number(Boolean(b.first)) - Number(Boolean(a.first)));
  for (const p of order) {
    const mid = Math.min(Math.max(p.cx, bounds.l + p.w / 2), bounds.r - p.w / 2);
    const candidates: { spot: LabelSpot; box: Box }[] = [
      { spot: { x: p.cx + 10, y: p.cy + 3.5, anchor: "start" }, box: { x0: p.cx + 9, y0: p.cy - 8, x1: p.cx + 10 + p.w, y1: p.cy + 5 } },
      { spot: { x: p.cx - 10, y: p.cy + 3.5, anchor: "end" }, box: { x0: p.cx - 10 - p.w, y0: p.cy - 8, x1: p.cx - 9, y1: p.cy + 5 } },
      { spot: { x: mid, y: p.cy - 11, anchor: "middle" }, box: { x0: mid - p.w / 2, y0: p.cy - 21, x1: mid + p.w / 2, y1: p.cy - 8 } },
      { spot: { x: mid, y: p.cy + 19, anchor: "middle" }, box: { x0: mid - p.w / 2, y0: p.cy + 8, x1: mid + p.w / 2, y1: p.cy + 21 } },
    ];
    const cost = (c: (typeof candidates)[number]) => {
      const inside = c.box.x0 >= bounds.l && c.box.x1 <= bounds.r && c.box.y0 >= bounds.t - 12 && c.box.y1 <= bounds.b;
      const hits = [...placed, ...dots.filter((_, i) => points[i]!.id !== p.id)].reduce((n, b) => n + overlap(c.box, b), 0);
      return (inside ? 0 : 1e6) + hits;
    };
    const best = candidates.find((c) => cost(c) === 0) ?? candidates.reduce((a, b) => (cost(b) < cost(a) ? b : a));
    placed.push(best.box);
    out.set(p.id, best.spot);
  }
  return out;
}
