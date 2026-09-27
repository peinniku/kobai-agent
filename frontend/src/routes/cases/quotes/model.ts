import type { Schemas } from "@/api/client";

export type QuoteRow = Schemas["QuoteRowOut"];
export type Extraction = Schemas["ExtractionOut"];
type DocViewOut = Schemas["DocumentViewOut"];
/** 原本の 1 片。位置（bbox）は [x0, top, x1, bottom] の割合（PDF のみ）。 */
export type Segment = Omit<DocViewOut["segments"][number], "bbox"> & { bbox: number[] | null };
export type DocView = Omit<DocViewOut, "segments"> & { segments: Segment[] };
export type Source = Extraction["sources"][string];
export type Issue = Extraction["issues"][number];

/** 読み取りの下書き（backend の QuoteDraft の JSON）。 */
export type DraftLine = {
  description: string;
  quantity: number | null;
  unit: string;
  unit_price: number | null;
  amount: number | null;
};
export type Shipping =
  | { mode: "included" }
  | { mode: "separate"; amount: number }
  | { mode: "free_over"; threshold: number; amount: number }
  | { mode: "unspecified" };
export type Delivery =
  | { kind: "arrival" | "shipment"; date: string }
  | { kind: "unspecified"; text?: string | null };
export type Draft = {
  supplier_name: string | null;
  supplier_code: string | null;
  quote_no: string | null;
  issued_on: string | null;
  valid_until: string | null;
  currency: string;
  tax_basis: "excluded" | "included" | "unknown";
  lines: DraftLine[];
  stated_subtotal: number | null;
  discount: number;
  shipping: Shipping;
  delivery: Delivery;
  min_order_qty: number | null;
  options: { id: string; name: string; unit_price: number; quantity: number }[];
  requirements: Record<string, string>;
  other_notes: string[];
};

export const QUOTE_STATUS_LABEL: Record<QuoteRow["status"], string> = {
  reading: "読み取り中",
  review: "確認待ち",
  active: "比較に入れました",
  cancelled: "取り消し",
};

const FORMAT_LABEL: Record<string, string> = {
  xlsx: "Excel",
  pdf: "PDF",
  scan_pdf: "スキャン PDF",
  image: "画像",
  csv: "CSV",
  docx: "Word",
  html: "Web 見積",
  eml: "メール",
};

export function formatLabel(format: string | null, filename: string | null): string {
  if (format && FORMAT_LABEL[format]) return FORMAT_LABEL[format];
  const ext = filename?.split(".").pop()?.toLowerCase();
  const byExt: Record<string, string> = {
    xlsx: "Excel", pdf: "PDF", jpg: "画像", jpeg: "画像", png: "画像", csv: "CSV", docx: "Word",
    html: "Web 見積", htm: "Web 見積", eml: "メール",
  };
  return ext ? (byExt[ext] ?? ext.toUpperCase()) : "原本";
}

export const SHIPPING_LABEL: Record<Shipping["mode"], string> = {
  included: "込み",
  separate: "別途",
  free_over: "一定額以上で無料",
  unspecified: "記載なし",
};

export const DELIVERY_LABEL: Record<Delivery["kind"], string> = {
  arrival: "着荷日",
  shipment: "出荷日",
  unspecified: "記載なし",
};

export const REQUIREMENT_LABEL: Record<string, string> = {
  base: "本体で満たす",
  option: "オプションで満たす",
  unsatisfiable: "満たせない",
  unknown: "不明",
};

/** 読み取りの出所：どの原本の、どこから、どう来た値か。 */
export function sourceLabel(meta: Extraction["meta"]): string {
  switch (meta.source) {
    case "live":
    case "cache":
      return meta.escalated ? `${modelName(meta.model)}（上位モデルで読み直し）` : modelName(meta.model);
    case "replay":
      return `${modelName(meta.model)}（記録済みの結果）`;
    case "oracle":
      return "デモ用の読み取り結果";
    case "manual":
      return "手入力";
    default:
      return "—";
  }
}

function modelName(model: string | null): string {
  if (!model) return "AI";
  if (model.startsWith("gemini")) return model.includes("lite") ? "Gemini Flash-Lite" : "Gemini Flash";
  if (model.startsWith("claude")) return "Claude";
  return model;
}

/** 出所の場所（where）か引用（quote）から、原本の中の 1 片を探す。 */
export function findSegment(segments: Segment[], src: Source | undefined): Segment | undefined {
  if (!src) return undefined;
  if (src.where) {
    const hit = segments.find((s) => s.loc === src.where);
    if (hit) return hit;
  }
  const key = normalize(src.quote);
  if (!key) return undefined;
  return segments.find((s) => normalize(s.text).includes(key)) ?? segments.find((s) => key.includes(normalize(s.text)) && normalize(s.text).length > 6);
}

export const normalize = (s: string) => s.normalize("NFKC").toLowerCase().replace(/[\s,，、¥￥\\]/g, "");

/** 直した場所（path）が、この項目（field）に当たるか。 */
export function covers(path: string, field: string): boolean {
  const p = path === "supplier_code" ? "supplier_name" : path;
  return field === p || field.startsWith(`${p}.`) || field.startsWith(`${p}[`) || p.startsWith(`${field}.`) || p.startsWith(`${field}[`);
}
