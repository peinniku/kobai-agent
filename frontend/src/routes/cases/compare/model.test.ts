import { arrivalCell, budgetCell, type Evaluation, headlineReason, orderQuotes, type QuoteEval, requirementCell, selectNote } from "./model";

const f = (rule_id: string, result: QuoteEval["findings"][number]["result"], message = "") => ({ rule_id, article: "", title: rule_id, result, message });

function q(over: Partial<QuoteEval> & { id: string }): QuoteEval {
  return {
    supplier: { code: over.id, name: over.id, rank: "A", on_time_rate: 95, status: "active" },
    headline: 0,
    total: 0,
    total_lower_bound: 0,
    arrival: "2026-10-16",
    status: "candidate",
    findings: [],
    options: [],
    breakdown: [],
    missing_fields: [],
    ...over,
  } as QuoteEval;
}

const ev = (quotes: QuoteEval[], priority: "cost" | "delivery") =>
  ({ quotes, recommendation: { priority } }) as unknown as Evaluation;

describe("orderQuotes", () => {
  const quotes = [
    q({ id: "tl", total: 2_340_000, status: "excluded" }),
    q({ id: "gts", total: 2_130_000, arrival: "2026-10-20" }),
    q({ id: "aoba", total: 2_220_000, arrival: "2026-10-16", status: "recommended" }),
  ];

  it("puts the recommendation first and excluded quotes last", () => {
    expect(orderQuotes(ev(quotes, "delivery")).map((x) => x.id)).toEqual(["aoba", "gts", "tl"]);
  });

  it("orders candidates by arrival under delivery priority and by cost otherwise", () => {
    const cands = [q({ id: "late-cheap", total: 1, arrival: "2026-10-20" }), q({ id: "early-dear", total: 2, arrival: "2026-10-10" })];
    expect(orderQuotes(ev(cands, "delivery")).map((x) => x.id)).toEqual(["early-dear", "late-cheap"]);
    expect(orderQuotes(ev(cands, "cost")).map((x) => x.id)).toEqual(["late-cheap", "early-dear"]);
  });
});

describe("cells", () => {
  it("states budget room or overrun in yen", () => {
    expect(budgetCell(q({ id: "a", total: 2_220_000 }), 2_300_000)).toMatchObject({ verdict: "pass", sub: "残り 80,000円" });
    expect(budgetCell(q({ id: "b", total: 2_340_000 }), 2_300_000)).toMatchObject({ verdict: "fail", text: "40,000円 超過" });
  });

  it("measures delivery slack against the desired date", () => {
    expect(arrivalCell(q({ id: "a", arrival: "2026-10-16" }), "2026-10-23").sub).toBe("希望納期の 7 日前");
    expect(arrivalCell(q({ id: "b", arrival: null }), "2026-10-23").verdict).toBe("missing");
  });

  it("names the option added to meet a requirement", () => {
    const c = requirementCell(
      q({ id: "tl", options: [{ id: "w", name: "保証延長", unit_price: 19_000, quantity: 15, required_for: "3 年保証", selected: false }] }),
    );
    expect(c).toMatchObject({ text: "保証延長を追加", sub: "+285,000円（総額に含む）" });
  });

  it("explains why a column is out", () => {
    expect(headlineReason(q({ id: "x", status: "excluded", findings: [f("R-A5", "fail")] }))).toBe("予算超過");
    expect(headlineReason(q({ id: "y", status: "waiting", missing_fields: ["shipping"] }))).toBe("送料の記載がない");
  });
});

describe("placeLabels", () => {
  it("近い 2 点のラベルは重ならない場所に分かれる", async () => {
    const { placeLabels } = await import("./TradeoffChart");
    const spots = placeLabels(
      [
        { id: "a", cx: 150, cy: 100, w: 80, first: true },
        { id: "b", cx: 160, cy: 98, w: 70 },
      ],
      { l: 40, r: 330, t: 28, b: 226 },
    );
    // ラベルの箱を描画と同じ規則で作り、2 つが重ならないこと
    const box = (s: { x: number; y: number; anchor: string }, w: number) => {
      const x0 = s.anchor === "start" ? s.x : s.anchor === "end" ? s.x - w : s.x - w / 2;
      return { x0, x1: x0 + w, y0: s.y - 11.5, y1: s.y + 1.5 };
    };
    const a = box(spots.get("a")!, 80);
    const b = box(spots.get("b")!, 70);
    const ox = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0);
    const oy = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0);
    expect(ox <= 0 || oy <= 0).toBe(true);
  });
});

describe("selectNote", () => {
  it("選べない会社には理由を、理由が要る会社には何の理由かを言葉で出す（条文番号は出さない）", () => {
    expect(selectNote(q({ id: "a", selectable: true }))).toBeNull();
    expect(selectNote(q({ id: "b", status: "excluded", selectable: false, findings: [f("R-A5", "fail")] }))).toEqual({ selectable: false, text: "予算超過のため選べません" });
    expect(selectNote(q({ id: "c", status: "needs_reason", selectable: true, findings: [f("R-B2", "fail")] }))).toEqual({
      selectable: true,
      text: "選べます。申請書に、評価が基準に届かないのに選ぶ理由が要ります",
    });
    expect(selectNote(q({ id: "d", status: "waiting", selectable: false, missing_fields: ["shipping"] }))?.text).toBe("送料の記載がないため、照会してから選べます");
  });
});
