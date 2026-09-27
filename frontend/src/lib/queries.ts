import { queryOptions } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";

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
  adminUsers: () =>
    queryOptions({
      queryKey: ["admin", "users"],
      queryFn: async () => unwrap(await api.GET("/api/admin/users")),
    }),
};
