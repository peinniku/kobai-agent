import { describe, expect, it } from "vitest";
import { covers, findSegment, formatLabel, type Segment } from "./model";

const seg = (loc: string, text: string): Segment => ({ loc, text, page: null, bbox: null });
const segments = [
  seg("p1 L24", "保証：メーカー標準保証1年（引取修理）"),
  seg("p1 L25", "※送料別途 15,000円（税抜）を申し受けます。"),
  seg("御見積書!E16", "148,000"),
];

describe("findSegment", () => {
  it("位置が合えばその片", () => {
    expect(findSegment(segments, { quote: "", where: "御見積書!E16", verified: true })?.loc).toBe("御見積書!E16");
  });
  it("位置がなければ、全角半角・桁区切りの違いを吸収して引用で探す", () => {
    expect(findSegment(segments, { quote: "送料別途　１５，０００円", where: "", verified: true })?.loc).toBe("p1 L25");
  });
  it("見つからなければ undefined", () => {
    expect(findSegment(segments, { quote: "値引き", where: "p9 L1", verified: false })).toBeUndefined();
  });
});

describe("covers", () => {
  it("直した場所の下の項目も含む", () => {
    expect(covers("lines[0]", "lines[0].unit_price")).toBe(true);
    expect(covers("shipping", "shipping.amount")).toBe(true);
    expect(covers("lines[0].unit_price", "lines[0]")).toBe(true);
    expect(covers("lines[0]", "lines[1].amount")).toBe(false);
  });
  it("仕入先は名前を読んでコードを選ぶ", () => {
    expect(covers("supplier_code", "supplier_name")).toBe(true);
  });
});

describe("formatLabel", () => {
  it("判定した形式、なければ拡張子から", () => {
    expect(formatLabel("scan_pdf", "a.pdf")).toBe("スキャン PDF");
    expect(formatLabel(null, "見積.xlsx")).toBe("Excel");
    expect(formatLabel(null, "a.eml")).toBe("メール");
    expect(formatLabel(null, null)).toBe("原本");
  });
});
