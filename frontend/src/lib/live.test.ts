import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { formatAgo } from "@/components/shell/Notifications";
import { invalidateFor } from "./live";

function keysInvalidated(type: string, actor: number | null, me = 7) {
  const qc = new QueryClient();
  const spy = vi.spyOn(qc, "invalidateQueries");
  invalidateFor(qc, { id: 1, case_no: "REQ-1", type, actor_id: actor, at: null }, me);
  return spy.mock.calls.map((c) => JSON.stringify((c[0] as { queryKey: unknown }).queryKey));
}

describe("出来事 → 取り直す問い合わせ", () => {
  it("見積の読み取りは、見積・比較・照会を取り直す", () => {
    const k = keysInvalidated("quote.read", null);
    expect(k).toEqual(expect.arrayContaining(['["cases"]', '["case","REQ-1"]', '["case","REQ-1","quotes"]', '["case","REQ-1","evaluation"]']));
  });
  it("他の人の決裁は申請書と承認待ちを取り直す", () => {
    const k = keysInvalidated("approval.approved", 3);
    expect(k).toEqual(expect.arrayContaining(['["approvals"]', '["case","REQ-1","application"]']));
  });
  it("自分の申請書の操作は、書いている本文を取り直さない", () => {
    const k = keysInvalidated("application.started", 7);
    expect(k).not.toContain('["case","REQ-1","application"]');
  });
});

describe("通知の時刻", () => {
  const now = Date.parse("2026-10-11T12:00:00Z");
  it("近いものは相対で", () => {
    expect(formatAgo("2026-10-11T11:59:30Z", now)).toBe("たった今");
    expect(formatAgo("2026-10-11T11:48:00Z", now)).toBe("12 分前");
    expect(formatAgo("2026-10-11T09:00:00Z", now)).toBe("3 時間前");
  });
});
