import { describe, expect, it } from "vitest";
import { stageOf } from "../workspace/ActionBar";
import { defaultPick, type RfqState } from "./useRfq";

const cand = (code: string, note: string | null = null) => ({
  code, name: code, rank: "A", on_time_rate: 95, note, language: "ja", contact_name: "", contact_email: "",
});

describe("見積依頼", () => {
  it("既定では注記のない会社から必要社数だけ選ぶ", () => {
    const st = { needed: 2, candidates: [cand("A"), cand("B", "第10条の基準未満"), cand("C"), cand("D")] } as unknown as RfqState;
    expect(defaultPick(st)).toEqual(["A", "C"]);
  });

  it("受付・見積回収中は①見積依頼、比較中は②", () => {
    expect(stageOf("received", "none")).toBe(1);
    expect(stageOf("collecting", undefined)).toBe(1);
    expect(stageOf("comparing", "none")).toBe(2);
    expect(stageOf("drafting", "drafting")).toBe(3);
    expect(stageOf("pending_approval", "pending")).toBe(4);
  });
});
