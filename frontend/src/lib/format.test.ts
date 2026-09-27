import { dueLabel, formatDateLong, formatDateShort, formatYenDelta, surname } from "./format";

describe("format", () => {
  it("formats dates with Japanese weekday", () => {
    expect(formatDateShort("2026-10-23")).toBe("10/23（金）");
    expect(formatDateLong("2026-10-12")).toBe("2026年10月12日（月）");
  });

  it("formats signed yen deltas", () => {
    expect(formatYenDelta(-170000)).toBe("−170,000円");
    expect(formatYenDelta(40000)).toBe("+40,000円");
    expect(formatYenDelta(0)).toBe("±0円");
  });

  it("labels due dates relative to today", () => {
    expect(dueLabel("2026-10-01", "2026-10-23")).toEqual({ text: "あと22日", tone: "muted" });
    expect(dueLabel("2026-10-01", "2026-10-05")).toEqual({ text: "あと4日", tone: "warn" });
    expect(dueLabel("2026-10-01", "2026-09-29")).toEqual({ text: "2日超過", tone: "fail" });
  });

  it("takes the surname for seals", () => {
    expect(surname("石田 恭介")).toBe("石田");
    expect(surname("Emily Carter")).toBe("Emily");
  });
});
