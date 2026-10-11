import { queryOptions } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { isLive } from "@/lib/live";

/** 画面で使う問い合わせ。キーと取得方法をここに集めておく。 */
export const q = {
  health: () =>
    queryOptions({
      queryKey: ["health"],
      queryFn: async () => unwrap(await api.GET("/api/health")),
      staleTime: 60_000,
    }),
  demoAccounts: () =>
    queryOptions({
      queryKey: ["demo-accounts"],
      queryFn: async () => unwrap(await api.GET("/api/auth/demo-accounts")),
      staleTime: Number.POSITIVE_INFINITY,
    }),
  cases: (params: { status?: string[]; q?: string } = {}) =>
    queryOptions({
      queryKey: ["cases", params],
      queryFn: async () => unwrap(await api.GET("/api/cases", { params: { query: params } })),
    }),
  case: (caseNo: string) =>
    queryOptions({
      queryKey: ["case", caseNo],
      queryFn: async () =>
        unwrap(await api.GET("/api/cases/{case_no}", { params: { path: { case_no: caseNo } } })),
    }),
  evaluation: (caseNo: string) =>
    queryOptions({
      queryKey: ["case", caseNo, "evaluation"],
      queryFn: async () =>
        unwrap(await api.GET("/api/cases/{case_no}/evaluation", { params: { path: { case_no: caseNo } } })),
    }),
  overview: () =>
    queryOptions({
      queryKey: ["cases", "overview"],
      queryFn: async () => unwrap(await api.GET("/api/cases/-/overview")),
    }),
  quotes: (caseNo: string) =>
    queryOptions({
      queryKey: ["case", caseNo, "quotes"],
      queryFn: async () =>
        unwrap(await api.GET("/api/cases/{case_no}/quotes", { params: { path: { case_no: caseNo } } })),
      // 読み取りの完了は SSE（quote.read）で届く。つながっていないあいだだけ、読み取り中は短い間隔で問い合わせる
      refetchInterval: (query) => (!isLive() && query.state.data?.some((r) => r.status === "reading") ? 1500 : false),
    }),
  extraction: (caseNo: string, key: string) =>
    queryOptions({
      queryKey: ["case", caseNo, "quotes", key],
      queryFn: async () =>
        unwrap(
          await api.GET("/api/cases/{case_no}/quotes/{key}/extraction", {
            params: { path: { case_no: caseNo, key } },
          }),
        ),
      refetchInterval: (query) => (!isLive() && query.state.data?.status === "reading" ? 1500 : false),
    }),
  documentView: (id: number) =>
    queryOptions({
      queryKey: ["document", id, "view"],
      queryFn: async () =>
        unwrap(await api.GET("/api/documents/{document_id}/view", { params: { path: { document_id: id } } })),
      staleTime: Number.POSITIVE_INFINITY,
    }),
  application: (caseNo: string) =>
    queryOptions({
      queryKey: ["case", caseNo, "application"],
      queryFn: async () =>
        unwrap(await api.GET("/api/cases/{case_no}/application", { params: { path: { case_no: caseNo } } })),
    }),
  approvals: () =>
    queryOptions({
      queryKey: ["approvals"],
      queryFn: async () => unwrap(await api.GET("/api/approvals")),
    }),
  suppliers: () =>
    queryOptions({
      queryKey: ["suppliers"],
      queryFn: async () => unwrap(await api.GET("/api/suppliers")),
      staleTime: 5 * 60_000,
    }),
  supplier: (code: string) =>
    queryOptions({
      queryKey: ["supplier", code],
      queryFn: async () =>
        unwrap(await api.GET("/api/suppliers/{code}", { params: { path: { code } } })),
    }),
  categories: () =>
    queryOptions({
      queryKey: ["categories"],
      queryFn: async () => unwrap(await api.GET("/api/categories")),
      staleTime: 5 * 60_000,
    }),
  products: () =>
    queryOptions({
      queryKey: ["products"],
      queryFn: async () => unwrap(await api.GET("/api/products")),
    }),
  budgets: () =>
    queryOptions({
      queryKey: ["budgets"],
      queryFn: async () => unwrap(await api.GET("/api/budgets")),
    }),
  approvalTiers: () =>
    queryOptions({
      queryKey: ["approval-tiers"],
      queryFn: async () => unwrap(await api.GET("/api/approval-tiers")),
      staleTime: Number.POSITIVE_INFINITY,
    }),
  // ホーム（どれも案件の出来事で取り直すよう、キーを "cases" の下に置く）
  homeTodos: () =>
    queryOptions({ queryKey: ["cases", "home", "todos"], queryFn: async () => unwrap(await api.GET("/api/home/todos")) }),
  homeRequests: () =>
    queryOptions({ queryKey: ["cases", "home", "requests"], queryFn: async () => unwrap(await api.GET("/api/home/requests")) }),
  homeDecisions: () =>
    queryOptions({ queryKey: ["cases", "home", "decisions"], queryFn: async () => unwrap(await api.GET("/api/home/decisions")) }),
  homeKpi: () =>
    queryOptions({ queryKey: ["cases", "home", "kpi"], queryFn: async () => unwrap(await api.GET("/api/home/kpi")), staleTime: 60_000 }),
  unroutedMail: () =>
    queryOptions({ queryKey: ["cases", "home", "unrouted"], queryFn: async () => unwrap(await api.GET("/api/mail/unrouted")) }),
  adminUsers: () =>
    queryOptions({
      queryKey: ["admin", "users"],
      queryFn: async () => unwrap(await api.GET("/api/admin/users")),
    }),
};
