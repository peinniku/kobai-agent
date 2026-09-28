import { afterEach, describe, expect, it, vi } from "vitest";
import { type AgentEvent, type Body, sectionText, streamAgent, withSection } from "./api";

function respondWith(chunks: Uint8Array[], status = 200) {
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      for (const x of chunks) c.enqueue(x);
      c.close();
    },
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(stream, { status })));
}

afterEach(() => vi.unstubAllGlobals());

describe("streamAgent", () => {
  it("読み込みの切れ目が行や文字の途中でも、イベントを 1 つずつ渡す", async () => {
    const text =
      'data: {"type":"delta","section":"selection_reason","text":"納期優先"}\n\n' +
      'data: {"type":"step","id":"write","status":"done","label":"下書きを書きました"}\n\n';
    const bytes = new TextEncoder().encode(text);
    // 「納」の UTF-8 の途中と、区切りの "\n\n" の間で切る
    const cut1 = bytes.indexOf(0xe7) + 1;
    const cut2 = text.indexOf("\n\n") + 1;
    respondWith([bytes.slice(0, cut1), bytes.slice(cut1, cut2 + 6), bytes.slice(cut2 + 6)]);

    const got: AgentEvent[] = [];
    await streamAgent("/x", {}, (e) => got.push(e), new AbortController().signal);
    expect(got).toEqual([
      { type: "delta", section: "selection_reason", text: "納期優先" },
      { type: "step", id: "write", status: "done", label: "下書きを書きました" },
    ]);
  });

  it("失敗したときはサーバーの説明を伝える", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "担当者だけが書けます" }), { status: 403 })));
    await expect(streamAgent("/x", {}, () => {}, new AbortController().signal)).rejects.toThrow("担当者だけが書けます");
  });
});

describe("欄の読み書き", () => {
  const body: Body = { selection_reason: "選定", non_selection: { "Q-1": "高い" }, special_reasons: { "A13-3": "納期" } };

  it("欄の鍵で読み、ほかの欄を変えずに書き換える", () => {
    expect(sectionText(body, "non_selection.Q-1")).toBe("高い");
    expect(sectionText(body, "special_reasons.A10")).toBe("");
    const next = withSection(body, "special_reasons.A13-3", "最安ではない");
    expect(next.special_reasons).toEqual({ "A13-3": "最安ではない" });
    expect(next.non_selection).toBe(body.non_selection);
    expect(body.special_reasons["A13-3"]).toBe("納期");
  });
});
