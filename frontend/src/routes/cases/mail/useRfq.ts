import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { api, type Schemas, unwrap } from "@/api/client";
import { isLive } from "@/lib/live";

export type RfqState = Schemas["RfqStateOut"];
export type Candidate = Schemas["CandidateOut"];
export type Mail = Schemas["MailOut"];
export type Draft = Schemas["DraftOut"] & { edited?: boolean };

export const mailQ = {
  rfq: (caseNo: string) =>
    queryOptions({
      queryKey: ["case", caseNo, "rfq"],
      queryFn: async () => unwrap(await api.GET("/api/cases/{case_no}/rfq", { params: { path: { case_no: caseNo } } })),
    }),
  mails: (caseNo: string, poll: boolean) =>
    queryOptions({
      queryKey: ["case", caseNo, "mails"],
      queryFn: async () => unwrap(await api.GET("/api/cases/{case_no}/mails", { params: { path: { case_no: caseNo } } })),
      // 届いた返信は SSE で知る。つながっていないあいだだけ、回答待ちなら軽く問い合わせる
      refetchInterval: () => (poll && !isLive() ? 4000 : false),
    }),
};

/** 候補の既定の選び方：注記（第 10 条の基準未満）のない会社から、必要社数だけ。 */
export function defaultPick(st: RfqState): string[] {
  return st.candidates.filter((c) => !c.note && !c.quoted).slice(0, st.needed).map((c) => c.code);
}

/** 見積依頼の段階の状態：候補の選択・下書き・送信・受信。ワークスペースの左（候補）、右（メール）、下のバーで共有する。 */
export function useRfq(caseNo: string, active: boolean) {
  const qc = useQueryClient();
  const state = useQuery({ ...mailQ.rfq(caseNo), enabled: active });
  const waiting = Boolean(state.data?.requests.some((r) => !r.answered_at && !r.declined));
  const mails = useQuery(mailQ.mails(caseNo, active && waiting));
  const [picked, setPicked] = useState<string[] | null>(null);
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [dueOn, setDueOn] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dueChanged, setDueChanged] = useState(false);

  const st = state.data;
  const requested = useMemo(() => new Set(st?.requests.map((r) => r.supplier_code) ?? []), [st]);
  // 既定の選び方は、まだどこにも依頼しておらず、見積も届いていないときだけ
  const selection = picked ?? (st && !st.requests.length && !st.candidates.some((c) => c.quoted) ? defaultPick(st) : []);
  const due = dueOn ?? st?.due_on ?? "";

  // 回答が届いたら、比較・見積の原本・経過も新しくする
  const answered = st?.requests.filter((r) => r.answered_at).length ?? 0;
  const inbound = mails.data?.filter((m) => m.direction === "in").length ?? 0;
  useEffect(() => {
    if (!inbound) return;
    void qc.invalidateQueries({ queryKey: ["case", caseNo, "rfq"] });
    void qc.invalidateQueries({ queryKey: ["case", caseNo, "quotes"] });
    void qc.invalidateQueries({ queryKey: ["case", caseNo], exact: true });
  }, [inbound, caseNo, qc]);

  const toggle = (code: string) => {
    setPicked((p) => {
      const cur = p ?? selection;
      return cur.includes(code) ? cur.filter((c) => c !== code) : [...cur, code];
    });
  };

  const makeDrafts = useMutation({
    mutationFn: async (codes: string[]) =>
      unwrap(
        await api.POST("/api/cases/{case_no}/rfq/drafts", {
          params: { path: { case_no: caseNo } },
          body: { suppliers: codes, due_on: due || null },
        }),
      ),
  });

  /** 選んだ会社の下書きをそろえる。直した下書きは残し、外した会社の下書きは捨てる。 */
  const review = async () => {
    setError(null);
    const keep = (drafts ?? []).filter((d) => selection.includes(d.supplier_code));
    const need = selection.filter((c) => !keep.some((d) => d.supplier_code === c));
    try {
      const fresh = need.length ? await makeDrafts.mutateAsync(need) : [];
      const all = [...keep, ...fresh];
      setDrafts(selection.map((c) => all.find((d) => d.supplier_code === c)!).filter(Boolean));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  // 下書きを開いたまま選択・回答期限を変えたら、下書きもそろえる
  const selKey = selection.join(",");
  const open = drafts !== null;
  useEffect(() => {
    if (open) void review();
    // 選択か回答期限が変わったときだけ
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selKey, open, due]);

  const editDraft = (code: string, patch: Partial<Pick<Draft, "subject" | "body">>) =>
    setDrafts((ds) => ds?.map((d) => (d.supplier_code === code ? { ...d, ...patch, edited: true } : d)) ?? null);

  const send = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/cases/{case_no}/rfq/send", {
          params: { path: { case_no: caseNo } },
          body: { due_on: due, mails: (drafts ?? []).map((d) => ({ supplier_code: d.supplier_code, subject: d.subject, body: d.body })) },
        }),
      ),
    onSuccess: (data) => {
      qc.setQueryData(mailQ.rfq(caseNo).queryKey, data);
      setDrafts(null);
      setDueChanged(false);
      setPicked(null);
      void qc.invalidateQueries({ queryKey: ["case", caseNo] });
    },
    onError: (e) => setError(e.message),
  });

  // 回答期限を過ぎた依頼に催促を送る（新しい期限は、いま依頼するときの既定の期限）
  const remind = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/cases/{case_no}/rfq/remind", {
          params: { path: { case_no: caseNo } },
          body: { due_on: st!.due_on },
        }),
      ),
    onSuccess: (data) => {
      qc.setQueryData(mailQ.rfq(caseNo).queryKey, data);
      void qc.invalidateQueries({ queryKey: ["case", caseNo] });
    },
    onError: (e) => setError(e.message),
  });

  const fetchNow = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/mail/fetch")),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["case", caseNo] }),
    onError: (e) => setError(e.message),
  });

  return {
    caseNo,
    state: st,
    loading: state.isPending,
    mails: mails.data ?? [],
    requested,
    selection,
    toggle,
    drafts,
    setDrafts,
    editDraft,
    review,
    reviewing: makeDrafts.isPending,
    due,
    setDue: (d: string) => {
      setDueOn(d);
      // 回答期限は本文に入る。直していない下書きは作り直し、直したものは残す（本文の期限は人が直す）
      setDrafts((ds) => (ds ? ds.filter((x) => x.edited) : null));
      setDueChanged(Boolean(drafts?.some((x) => x.edited)));
    },
    dueChanged,
    send,
    fetchNow,
    remind,
    answered,
    error,
    setError,
  };
}

export type Rfq = ReturnType<typeof useRfq>;
