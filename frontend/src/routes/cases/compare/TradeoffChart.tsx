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
          // ラベルは右に置き、右端や希望納期の線を越えるなら左へ。どちらも入らなければ点の上に置く
          const labelW = short(q.supplier.name).length * LABEL_PX;
          const limitRight = cx_ < sx(desired) ? sx(desired) - 4 : W - PAD.r;
          const fitsRight = cx_ + 10 + labelW <= limitRight;
          const fitsLeft = cx_ - 10 - labelW >= PAD.l;
          const labelLeft = !fitsRight && fitsLeft;
          const above = !fitsRight && !fitsLeft;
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
                x={above ? Math.min(Math.max(cx_, PAD.l + labelW / 2), W - PAD.r - labelW / 2) : labelLeft ? cx_ - 10 : cx_ + 10}
                y={above ? cy_ - 11 : cy_ + 3.5}
                fontSize="11"
                fontWeight={rec ? 700 : 500}
                fill={rec ? "var(--accent-ink)" : excluded ? "var(--fail-ink)" : "var(--ink-2)"}
                textAnchor={above ? "middle" : labelLeft ? "end" : "start"}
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
