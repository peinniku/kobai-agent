import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, type Schemas, unwrap } from "@/api/client";
import { isLive } from "@/lib/live";

export type InquiryState = Schemas["InquiryStateOut"];
export type Inquiry = Schemas["InquiryOut"];
export type InquiryDraft = Schemas["InquiryDraftOut"] & { edited?: boolean };

/** 照会の段階の状態：何を尋ねるか・下書き・送信・回答（補った値と取り消し）。 */
export function useInquiry(caseNo: string, active: boolean) {
  const qc = useQueryClient();
  const state = useQuery({
    queryKey: ["case", caseNo, "inquiries"],
    queryFn: async () => unwrap(await api.GET("/api/cases/{case_no}/inquiries", { params: { path: { case_no: caseNo } } })),
    enabled: active,
    // 補った結果は SSE で知る。つながっていないあいだだけ、回答待ちなら軽く問い合わせる
    refetchInterval: (q) => (!isLive() && q.state.data?.inquiries.some((i) => i.status === "sent") ? 4000 : false),
  });
  const [drafts, setDrafts] = useState<InquiryDraft[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // 回答が届いて補われたら、判定・案件・メールも新しくする
  const settled = state.data?.inquiries.filter((i) => i.status !== "sent").length ?? 0;
  useEffect(() => {
    if (!settled) return;
    void qc.invalidateQueries({ queryKey: ["case", caseNo, "evaluation"] });
    void qc.invalidateQueries({ queryKey: ["case", caseNo, "mails"] });
    void qc.invalidateQueries({ queryKey: ["case", caseNo], exact: true });
    void qc.invalidateQueries({ queryKey: ["case", caseNo, "application"] });
  }, [settled, caseNo, qc]);

  const makeDrafts = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/cases/{case_no}/inquiries/drafts", { params: { path: { case_no: caseNo } }, body: {} })),
    onSuccess: (d) => setDrafts(d),
    onError: (e) => setError(e.message),
  });

  const send = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/cases/{case_no}/inquiries/send", {
          params: { path: { case_no: caseNo } },
          body: { mails: (drafts ?? []).map((d) => ({ quote_key: d.quote_key, subject: d.subject, body: d.body })) },
        }),
      ),
    onSuccess: (data) => {
      qc.setQueryData(["case", caseNo, "inquiries"], data);
      setDrafts(null);
      void qc.invalidateQueries({ queryKey: ["case", caseNo] });
    },
    onError: (e) => setError(e.message),
  });

  const undo = useMutation({
    mutationFn: async (id: number) =>
      unwrap(await api.POST("/api/cases/{case_no}/inquiries/{inquiry_id}/undo", { params: { path: { case_no: caseNo, inquiry_id: id } } })),
    onSuccess: (data) => {
      qc.setQueryData(["case", caseNo, "inquiries"], data);
      void qc.invalidateQueries({ queryKey: ["case", caseNo] });
    },
    onError: (e) => setError(e.message),
  });

  return {
    state: state.data,
    drafts,
    setDrafts,
    editDraft: (key: string, patch: Partial<Pick<InquiryDraft, "subject" | "body">>) =>
      setDrafts((ds) => ds?.map((d) => (d.quote_key === key ? { ...d, ...patch, edited: true } : d)) ?? null),
    review: () => {
      setError(null);
      makeDrafts.mutate();
    },
    reviewing: makeDrafts.isPending,
    send,
    undo,
    error,
  };
}

export type InquirySession = ReturnType<typeof useInquiry>;
