const yen = new Intl.NumberFormat("ja-JP");
const WEEKDAYS = ["日", "月", "火", "水", "木", "金", "土"] as const;

/** 1234567 → "1,234,567"（円記号は見た目側で付ける） */
export const formatNumber = (n: number) => yen.format(n);

export const formatYen = (n: number) => `¥${yen.format(n)}`;

/** 符号付き差額：-80000 → "−80,000円"、+40000 → "+40,000円" */
export const formatYenDelta = (n: number) =>
  n === 0 ? "±0円" : `${n > 0 ? "+" : "−"}${yen.format(Math.abs(n))}円`;

export const formatPercent = (ratio: number, digits = 1) => `${(ratio * 100).toFixed(digits)}%`;

/** "2026-10-23" を暦日として扱う（タイムゾーンでずれないよう UTC で組み立てる） */
export function parseDate(iso: string): Date {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(Date.UTC(y!, (m ?? 1) - 1, d ?? 1));
}

/** "10/23（金）" */
export function formatDateShort(iso: string) {
  const d = parseDate(iso);
  return `${d.getUTCMonth() + 1}/${d.getUTCDate()}（${WEEKDAYS[d.getUTCDay()]}）`;
}

/** "2026年10月23日（金）" */
export function formatDateLong(iso: string) {
  const d = parseDate(iso);
  return `${d.getUTCFullYear()}年${d.getUTCMonth() + 1}月${d.getUTCDate()}日（${WEEKDAYS[d.getUTCDay()]}）`;
}

/** 今日から見た日数：正なら「あと n 日」、負なら「n 日超過」 */
export function daysFrom(todayIso: string, targetIso: string): number {
  return Math.round((parseDate(targetIso).getTime() - parseDate(todayIso).getTime()) / 86_400_000);
}

export function dueLabel(todayIso: string, targetIso: string): { text: string; tone: "fail" | "warn" | "muted" } {
  const n = daysFrom(todayIso, targetIso);
  if (n < 0) return { text: `${-n}日超過`, tone: "fail" };
  if (n === 0) return { text: "本日", tone: "warn" };
  if (n <= 7) return { text: `あと${n}日`, tone: "warn" };
  return { text: `あと${n}日`, tone: "muted" };
}

const dtf = new Intl.DateTimeFormat("ja-JP", {
  timeZone: "Asia/Tokyo",
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** タイムスタンプを東京時間で "9/18 11:00" */
export const formatDateTime = (iso: string) => dtf.format(new Date(iso));

/** 名前から名字だけ（印影用）："石田 恭介" → "石田" */
export const surname = (name: string) => name.split(/[\s　]/)[0] ?? name;
