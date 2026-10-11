import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Download, LoaderCircle } from "lucide-react";
import { useState } from "react";
import { api, type Schemas, unwrap } from "@/api/client";
import { useCrumbs } from "@/components/shell/crumbs";
import { Button } from "@/components/ui/Button";
import { PageTitle, Panel } from "@/components/ui/Panel";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, ErrorState, RowsSkeleton } from "@/components/ui/States";
import { ROLE_LABEL, type Role } from "@/lib/auth";
import { cx } from "@/lib/cx";
import { describeEvent } from "@/lib/events";
import { formatDateTime, formatNumber } from "@/lib/format";
import { q } from "@/lib/queries";

type Tab = "events" | "judgments" | "llm" | "work";
type Ev = Schemas["AuditEventOut"];

const KINDS = [
  { value: "", label: "すべての種類" },
  { value: "quote", label: "見積" },
  { value: "mail", label: "メール・依頼" },
  { value: "inquiry", label: "照会" },
  { value: "application", label: "申請書・選定" },
  { value: "approval", label: "決裁" },
  { value: "admin", label: "管理者の是正" },
  { value: "master", label: "マスタの変更" },
  { value: "case", label: "受付・割当" },
];

const select =
  "h-9 rounded-lg border border-line-2 bg-panel px-2.5 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line";

/** 監査（管理者）：誰がいつ何をしたか、人の判断の記録、LLM の呼び出し（docs/m6_operations.md §5.1）。 */
export function AuditPage() {
  useCrumbs(["監査"], "audit");
  const [tab, setTab] = useState<Tab>("events");
  return (
    <div>
      <PageTitle title="監査" meta={<span>誰が・いつ・何をしたか。人が判断したところと、AI を呼んだ記録も、ここからたどれます。</span>} />
      <Segmented
        label="表示"
        value={tab}
        onChange={setTab}
        options={[
          { value: "events", label: "出来事" },
          { value: "judgments", label: "人の判断" },
          { value: "llm", label: "AI の呼び出し" },
          { value: "work", label: "作業時間" },
        ]}
        className="mb-5"
      />
      {tab === "events" && <Events />}
      {tab === "judgments" && <Judgments />}
      {tab === "llm" && <LlmCalls />}
      {tab === "work" && <WorkTime />}
    </div>
  );
}

type Filters = { days: number; kind: string; actor: string; case_no: string };

async function fetchEvents(f: Filters, before: string | null, limit: number) {
  return unwrap(
    await api.GET("/api/admin/audit/events", {
      params: { query: { days: f.days, kind: f.kind || null, actor: f.actor || null, case_no: f.case_no || null, before, limit } },
    }),
  );
}

function csv(rows: Ev[]): string {
  const esc = (v: string) => `"${v.replace(/"/g, '""')}"`;
  const head = ["日時", "案件", "件名", "誰", "ロール", "種類", "内容"];
  const lines = rows.map((e) =>
    [formatDateTime(e.at), e.case_no, e.case_title, e.actor_name ?? "システム", e.actor_role ? (ROLE_LABEL[e.actor_role as Role] ?? e.actor_role) : "", e.type, describeEvent(e)].map(esc).join(","),
  );
  return "﻿" + [head.map(esc).join(","), ...lines].join("\r\n"); // Excel でも文字化けしないよう BOM 付き
}

function Events() {
  const [f, setF] = useState<Filters>({ days: 30, kind: "", actor: "", case_no: "" });
  const [caseInput, setCaseInput] = useState("");
  const [exporting, setExporting] = useState(false);
  const users = useQuery(q.adminUsers());
  const list = useInfiniteQuery({
    queryKey: ["admin", "audit", "events", f],
    queryFn: ({ pageParam }) => fetchEvents(f, pageParam, 100),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_before,
  });
  const rows = list.data?.pages.flatMap((p) => p.items) ?? [];

  const exportCsv = async () => {
    setExporting(true);
    try {
      const all = await fetchEvents(f, null, 5000);
      const blob = new Blob([csv(all.items)], { type: "text/csv;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `kobai-audit-${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
    } finally {
      setExporting(false);
    }
  };

  return (
    <Panel flush>
      <div className="flex flex-wrap items-center gap-2 px-5 pt-4 pb-3">
        <select aria-label="期間" value={f.days} onChange={(e) => setF({ ...f, days: Number(e.target.value) })} className={select}>
          <option value={7}>直近 7 日</option>
          <option value={30}>直近 30 日</option>
          <option value={90}>直近 90 日</option>
          <option value={365}>直近 1 年</option>
        </select>
        <select aria-label="種類" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} className={select}>
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
        <select aria-label="誰" value={f.actor} onChange={(e) => setF({ ...f, actor: e.target.value })} className={select}>
          <option value="">すべての人</option>
          <option value="system">システム（自動）</option>
          {(users.data ?? []).map((u) => (
            <option key={u.login} value={u.login}>
              {u.name}
            </option>
          ))}
        </select>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setF({ ...f, case_no: caseInput.trim().toUpperCase() });
          }}
        >
          <input
            aria-label="案件番号"
            value={caseInput}
            onChange={(e) => setCaseInput(e.target.value)}
            onBlur={() => setF({ ...f, case_no: caseInput.trim().toUpperCase() })}
            placeholder="案件番号（REQ-2026-0525）"
            className={cx(select, "w-56")}
          />
        </form>
        <Button variant="secondary" size="sm" className="ml-auto" onClick={() => void exportCsv()} disabled={exporting || !rows.length}>
          {exporting ? <LoaderCircle className="size-3.5 animate-spin" /> : <Download className="size-3.5" />}
          CSV で書き出す
        </Button>
      </div>
      {list.isPending ? (
        <RowsSkeleton rows={6} />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : rows.length === 0 ? (
        <div className="px-5 pb-5">
          <EmptyState title="この条件の出来事はありません">期間を広げるか、種類・人の絞り込みを外してください。</EmptyState>
        </div>
      ) : (
        <>
          <ul className="appear border-t border-line">
            {rows.map((e) => (
              <li key={e.id} className="grid grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-0.5 border-b border-line px-5 py-2.5 last:border-b-0 md:grid-cols-[9.5rem_minmax(0,1fr)_14rem_9rem] md:items-baseline">
                <span className="num text-xs text-ink-3">{formatDateTime(e.at)}</span>
                <span className="text-sm text-ink">{describeEvent(e)}</span>
                <Link to="/cases/$caseNo" params={{ caseNo: e.case_no }} className="min-w-0 truncate text-xs text-ink-2 hover:text-accent-ink hover:underline">
                  <span className="font-mono">{e.case_no}</span> {e.case_title}
                </Link>
                <span className="truncate text-xs text-ink-2">{e.actor_name ?? <span className="text-ink-3">システム</span>}</span>
              </li>
            ))}
          </ul>
          <div className="flex items-center justify-center gap-3 px-5 py-3">
            {list.hasNextPage ? (
              <Button variant="ghost" size="sm" onClick={() => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
                {list.isFetchingNextPage && <LoaderCircle className="size-3.5 animate-spin" />}
                さらに古いものを見る
              </Button>
            ) : (
              <span className="text-xs text-ink-3">ここまでで全部です（{rows.length} 件）</span>
            )}
          </div>
        </>
      )}
    </Panel>
  );
}

const JUDGE_KIND: Record<string, { label: string; tone: string }> = {
  reason: { label: "理由を書いた", tone: "bg-accent-soft text-accent-ink" },
  acknowledged: { label: "指摘を確認済みに", tone: "bg-warn-soft text-warn-ink" },
  undone: { label: "補った値を取消", tone: "bg-sunken text-ink-2" },
  correction: { label: "管理者の是正", tone: "bg-fail-soft text-fail-ink" },
  master: { label: "マスタの変更", tone: "bg-info-soft text-info-ink" },
};

function Judgments() {
  const [days, setDays] = useState(90);
  const list = useQuery({
    queryKey: ["admin", "audit", "judgments", days],
    queryFn: async () => unwrap(await api.GET("/api/admin/audit/judgments", { params: { query: { days } } })),
  });
  return (
    <Panel
      title="人の判断の記録"
      meta="規程が理由を求めたところ、検証の指摘を人が確かめて通したところ、管理者が直したところ"
      action={
        <select aria-label="期間" value={days} onChange={(e) => setDays(Number(e.target.value))} className={select}>
          <option value={30}>直近 30 日</option>
          <option value={90}>直近 90 日</option>
          <option value={365}>直近 1 年</option>
        </select>
      }
      flush
    >
      {list.isPending ? (
        <RowsSkeleton rows={4} />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : list.data.length === 0 ? (
        <div className="px-5 pb-5">
          <EmptyState title="この期間に人が判断した記録はありません">規程の理由を書いて提出したり、管理者が案件を直したりすると、ここに残ります。</EmptyState>
        </div>
      ) : (
        <ul className="appear border-t border-line">
          {list.data.map((j, i) => {
            const k = JUDGE_KIND[j.kind] ?? JUDGE_KIND.reason!;
            return (
              <li key={i} className="border-b border-line px-5 py-3 last:border-b-0">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-3">
                  <span className={cx("inline-flex h-5 items-center rounded-full px-2 text-2xs font-medium", k.tone)}>{k.label}</span>
                  <span className="num">{formatDateTime(j.at)}</span>
                  {j.by && <span>{j.by}</span>}
                  {/^REQ-\d{4}-\d{4}$/.test(j.case_no) ? (
                    <Link to="/cases/$caseNo" params={{ caseNo: j.case_no }} className="min-w-0 truncate hover:text-accent-ink hover:underline">
                      <span className="font-mono">{j.case_no}</span> {j.case_title}
                    </Link>
                  ) : (
                    <span className="min-w-0 truncate">
                      {j.case_title}
                      {j.case_no !== "—" && <span className="font-mono">・判定が変わった案件 {j.case_no}</span>}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-sm font-medium text-ink">{j.label}</p>
                {j.text && <p className="mt-0.5 text-sm leading-6 text-ink-2">「{j.text}」</p>}
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

const TASK: Record<string, string> = {
  extract: "見積の読み取り",
  draft: "申請書の起草",
  revise: "申請書の修正",
  inquiry_answer: "照会の回答の読み取り",
};

function LlmCalls() {
  const [days, setDays] = useState(7);
  const list = useQuery({
    queryKey: ["admin", "audit", "llm", days],
    queryFn: async () => unwrap(await api.GET("/api/admin/audit/llm", { params: { query: { days } } })),
  });
  return (
    <Panel
      title="AI の呼び出し"
      meta={list.data ? `${list.data.calls} 回・${formatNumber(Math.round(list.data.total_cost_jpy * 100) / 100)} 円（記録の再生・キャッシュは呼んでいないので含みません）` : undefined}
      action={
        <select aria-label="期間" value={days} onChange={(e) => setDays(Number(e.target.value))} className={select}>
          <option value={1}>今日</option>
          <option value={7}>直近 7 日</option>
          <option value={30}>直近 30 日</option>
        </select>
      }
      flush
    >
      {list.isPending ? (
        <RowsSkeleton rows={4} />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <div className="px-5 pb-5">
          <EmptyState title="この期間に AI を呼んだ記録はありません">記録済みの応答だけで動いているときは、ここには出ません。</EmptyState>
        </div>
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="text-left text-xs text-ink-3">
              <tr>
                <th className="px-5 py-2.5 font-medium">日時</th>
                <th className="px-3 py-2.5 font-medium">用途</th>
                <th className="px-3 py-2.5 font-medium">モデル</th>
                <th className="px-3 py-2.5 text-right font-medium">入力 / 出力</th>
                <th className="px-3 py-2.5 text-right font-medium">時間</th>
                <th className="px-5 py-2.5 text-right font-medium">費用</th>
              </tr>
            </thead>
            <tbody className="num">
              {list.data.items.map((r, i) => (
                <tr key={i} className="border-t border-line">
                  <td className="px-5 py-2 text-xs text-ink-2">{formatDateTime(r.at)}</td>
                  <td className="px-3 py-2 text-ink">{TASK[r.task] ?? r.task}</td>
                  <td className="px-3 py-2 text-xs text-ink-2">{r.model}</td>
                  <td className="px-3 py-2 text-right text-xs text-ink-2">
                    {formatNumber(r.input_tokens)} / {formatNumber(r.output_tokens)}
                  </td>
                  <td className="px-3 py-2 text-right text-xs text-ink-2">{(r.latency_ms / 1000).toFixed(1)} 秒</td>
                  <td className="px-5 py-2 text-right text-ink">{r.cost_jpy != null ? `${r.cost_jpy.toFixed(2)} 円` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

const PHASES = ["rfq", "read", "compare", "write"] as const;

/** 作業時間の実測（docs/m7_evaluation.md §5）：案件ごと・工程ごとの操作時間と、As-Is（主観）との比較。 */
function WorkTime() {
  const w = useQuery({
    queryKey: ["admin", "work-time"],
    queryFn: async () => unwrap(await api.GET("/api/admin/work-time")),
  });
  if (w.isPending) return <RowsSkeleton rows={4} />;
  if (w.isError) return <ErrorState error={w.error} onRetry={() => w.refetch()} />;
  const d = w.data;
  const asIsTotal = Object.values(d.as_is).reduce((a, b) => a + b, 0);
  return (
    <Panel
      title="作業時間"
      meta="画面で操作していた時間（タブが前にあり、30 秒以内に操作があった時間）。待ち時間は含まない"
      flush
    >
      {d.cases.length === 0 ? (
        <div className="px-5 pb-5">
          <EmptyState title="まだ測った案件はありません">make measure-cases で実測用の案件を作り、購買担当で依頼から提出まで進めると、ここに出ます。</EmptyState>
        </div>
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="text-left text-xs text-ink-3">
              <tr>
                <th className="px-5 py-2.5 font-medium">案件</th>
                {PHASES.map((p) => (
                  <th key={p} className="px-3 py-2.5 text-right font-medium">{d.phases[p]}</th>
                ))}
                <th className="px-5 py-2.5 text-right font-medium">合計</th>
              </tr>
            </thead>
            <tbody className="num">
              <tr className="border-t border-line bg-panel-2 text-ink-2">
                <td className="px-5 py-2 text-xs">As-Is（担当者の主観、1 件あたり）</td>
                {PHASES.map((p) => (
                  <td key={p} className="px-3 py-2 text-right">{d.as_is[p]} 分</td>
                ))}
                <td className="px-5 py-2 text-right">{asIsTotal} 分</td>
              </tr>
              <tr className="border-t border-line font-semibold text-ink">
                <td className="px-5 py-2 text-xs">中央値（提出まで進んだ案件）</td>
                {PHASES.map((p) => (
                  <td key={p} className="px-3 py-2 text-right">{d.median[p]} 分</td>
                ))}
                <td className="px-5 py-2 text-right">{d.median.total} 分</td>
              </tr>
              {d.cases.map((c) => (
                <tr key={`${c.case_no}-${c.user}`} className="border-t border-line">
                  <td className="px-5 py-2">
                    <Link to="/cases/$caseNo" params={{ caseNo: c.case_no }} aria-label={`${c.case_no}（${c.user}）`} className="hover:underline">
                      <span className="font-mono text-xs">{c.case_no}</span> <span className="text-ink-2">{c.user}</span>
                    </Link>
                  </td>
                  {PHASES.map((p) => (
                    <td key={p} className="px-3 py-2 text-right text-ink-2">{c.minutes[p] ?? 0} 分</td>
                  ))}
                  <td className="px-5 py-2 text-right text-ink">{c.total} 分</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
