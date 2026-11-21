import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ApiError, api, type Schemas, tokenStore, unwrap } from "@/api/client";

export type App = Schemas["ApplicationOut"];
export type Version = Schemas["VersionOut"];
export type Body = Schemas["ApplicationBody"];
export type Issue = Schemas["CheckIssue"];
export type Fact = Schemas["FactOut"];

/** エージェントが流してくる出来事（docs/m4_application.md §3.2）。 */
export type AgentEvent =
  | { type: "step"; id: string; status: "running" | "done"; label: string }
  | { type: "delta"; section: string; text: string }
  | { type: "check"; result: Schemas["CheckResult"] }
  | { type: "result"; body: Body; check: Schemas["CheckResult"]; author: string; version: number }
  | { type: "proposal"; body: Body; check: Schemas["CheckResult"]; base_number: number }
  | { type: "error"; message: string };

/** POST で SSE を受ける（EventSource は GET しか使えないので fetch で読む）。 */
export async function streamAgent(
  url: string,
  body: unknown,
  onEvent: (e: AgentEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const t = tokenStore.get();
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(t ? { Authorization: `Bearer ${t}` } : {}) },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.body) {
    let message = `通信に失敗しました（${r.status}）`;
    try {
      const j = await r.json();
      if (typeof j?.detail === "string") message = j.detail;
    } catch {
      /* 本文が JSON でない */
    }
    throw new ApiError(r.status, message);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      for (const line of chunk.split("\n")) {
        if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6)) as AgentEvent);
      }
    }
  }
}

/** 申請書の操作。終わったら申請書・案件・比較を新しくする。 */
export function useApplicationActions(caseNo: string) {
  const qc = useQueryClient();
  const path = { case_no: caseNo };
  const put = (a: App) => {
    qc.setQueryData(["case", caseNo, "application"], a);
    void qc.invalidateQueries({ queryKey: ["case", caseNo], refetchType: "active" });
    void qc.invalidateQueries({ queryKey: ["cases"] });
    void qc.invalidateQueries({ queryKey: ["approvals"] });
  };
  const saveVersion = useMutation({
    mutationFn: async (v: { body: Body; author_kind?: "ai" | "human"; instruction?: string | null; base_number: number | null }) =>
      unwrap(
        await api.POST("/api/cases/{case_no}/application/versions", {
          params: { path },
          body: { ...v, author_kind: v.author_kind ?? "human" },
        }),
      ),
    onSuccess: put,
  });
  const restore = useMutation({
    mutationFn: async (n: number) =>
      unwrap(await api.POST("/api/cases/{case_no}/application/versions/{number}/restore", { params: { path: { ...path, number: n } } })),
    onSuccess: put,
  });
  const acknowledge = useMutation({
    mutationFn: async (i: Issue) =>
      unwrap(await api.POST("/api/cases/{case_no}/application/acknowledge", {
        params: { path },
        body: { section: i.section, span: i.span ?? null, kind: i.kind, message: i.message },
      })),
    onSuccess: put,
  });
  const submit = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/cases/{case_no}/application/submit", { params: { path } })),
    onSuccess: put,
  });
  const withdraw = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/cases/{case_no}/application/withdraw", { params: { path } })),
    onSuccess: put,
  });
  const approve = useMutation({
    mutationFn: async (comment: string | null) =>
      unwrap(await api.POST("/api/cases/{case_no}/application/approve", { params: { path }, body: { comment, targets: [] } })),
    onSuccess: (data) => {
      put(data);
      void qc.invalidateQueries({ queryKey: ["approvals"] });
      // 決裁が済んだことは操作バーが示す。次の決裁者へ回ったときだけ知らせる
      if (data.status !== "approved") toast.success("承認しました。次の決裁者へ回しました");
    },
  });
  const giveBack = useMutation({
    mutationFn: async (v: { comment: string; targets: { section: string }[] }) =>
      unwrap(await api.POST("/api/cases/{case_no}/application/return", { params: { path }, body: v })),
    onSuccess: (data) => {
      put(data);
      void qc.invalidateQueries({ queryKey: ["approvals"] });
      toast.success("差し戻しました。担当者に知らせました");
    },
  });
  return { saveVersion, restore, acknowledge, submit, withdraw, approve, giveBack };
}

/** 発注先と任意オプションの選択。 */
export function useSelection(caseNo: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { quote: string | null; optional: Record<string, string[]> }) => {
      await api.POST("/api/cases/{case_no}/selection", { params: { path: { case_no: caseNo } }, body: v });
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["case", caseNo] }),
  });
}

/** 申請書の占有：開いている間は 2 分ごとに延ばし、閉じたら手放す。 */
export async function lockCase(caseNo: string, on: boolean): Promise<void> {
  if (on) await api.POST("/api/cases/{case_no}/lock", { params: { path: { case_no: caseNo } } });
  else await api.DELETE("/api/cases/{case_no}/lock", { params: { path: { case_no: caseNo } } });
}

/** 本文の欄の名前（selection_reason / non_selection.Q-1 / special_reasons.A13-3）で値を取り出す・置く。 */
export function sectionText(body: Body, key: string): string {
  if (key === "selection_reason") return body.selection_reason ?? "";
  const [kind, id] = key.split(".", 2) as [string, string];
  const map = (kind === "non_selection" ? body.non_selection : body.special_reasons) ?? {};
  return map[id] ?? "";
}

export function withSection(body: Body, key: string, text: string): Body {
  if (key === "selection_reason") return { ...body, selection_reason: text };
  const [kind, id] = key.split(".", 2) as [string, string];
  if (kind === "non_selection") return { ...body, non_selection: { ...body.non_selection, [id]: text } };
  return { ...body, special_reasons: { ...body.special_reasons, [id]: text } };
}
