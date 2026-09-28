import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { ArrowLeft, Check, Eye, Lock, PenLine, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useCrumbs } from "@/components/shell/crumbs";
import { Button } from "@/components/ui/Button";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";
import {
  type App,
  type Body,
  type Issue,
  lockCase,
  sectionText,
  streamAgent,
  useApplicationActions,
  withSection,
} from "./api";
import { type Section, SectionBlock, SelectionSummary, sectionsOf } from "./DocumentView";
import {
  AgentSteps,
  ApprovalBar,
  FactsPanel,
  InstructionBar,
  ReadyBar,
  ReturnBanner,
  RoutePanel,
  type Step,
  VersionsMenu,
  savePreset,
} from "./Panels";

const STATUS = {
  none: { label: "未作成", tone: "bg-sunken text-ink-2" },
  drafting: { label: "作成中", tone: "bg-accent-soft text-accent-ink" },
  pending: { label: "承認待ち", tone: "bg-accent text-on-accent" },
  returned: { label: "差し戻し", tone: "bg-warn-soft text-warn-ink" },
  approved: { label: "承認済み", tone: "bg-pass-soft text-pass-ink" },
} as const;

type Proposal = { body: Body; base: number; instruction: string };
type Floating = { x: number; y: number; section: string; text: string } | null;

/** 申請書の画面：事実（左）と申請書（中央）、下に指示欄。決裁者には同じ画面を読み取り専用で。 */
export function ApplicationPage() {
  const { caseNo } = useParams({ from: "/app/cases/$caseNo/application" });
  useCrumbs(
    [
      <Link key="c" to="/cases" className="hover:text-ink">案件</Link>,
      <Link key="n" to="/cases/$caseNo" params={{ caseNo }} className="hover:text-ink">{caseNo}</Link>,
      "購買申請書",
    ],
    `${caseNo}/application`,
  );
  const appQ = useQuery(q.application(caseNo));
  const detail = useQuery(q.case(caseNo));
  const qc = useQueryClient();
  const actions = useApplicationActions(caseNo);

  const [steps, setSteps] = useState<Step[]>([]);
  const [live, setLive] = useState<Record<string, string> | null>(null);
  const [writing, setWriting] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [decisions, setDecisions] = useState<Record<string, "accepted" | "rejected">>({});
  const [instruction, setInstruction] = useState("");
  const [scope, setScope] = useState<{ section: string; text: string; label: string } | null>(null);
  const [floating, setFloating] = useState<Floating>(null);
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [presetsSaved, setPresets] = useState<string[] | null>(null);
  const abort = useRef<AbortController | null>(null);
  const docRef = useRef<HTMLElement>(null);

  const app = appQ.data;
  const canEdit = Boolean(app?.can_edit && !app.lock_holder);
  const presets = presetsSaved ?? app?.presets ?? [];

  // 占有：開いている間は取り続け、閉じたら手放す
  useEffect(() => {
    if (!app?.can_edit) return;
    void lockCase(caseNo, true).catch(() => {});
    const t = setInterval(() => void lockCase(caseNo, true).catch(() => {}), 120_000);
    return () => {
      clearInterval(t);
      void lockCase(caseNo, false).catch(() => {});
    };
  }, [caseNo, app?.can_edit]);

  const stop = useCallback(() => abort.current?.abort(), []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && running) stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [running, stop]);

  // 本文の文字を選ぶと「ここを直す」を出す（選んだ範囲だけを直させる）
  const selectable = canEdit && !running;
  useEffect(() => {
    if (!selectable) return;
    const onUp = (e: globalThis.MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target || !docRef.current?.contains(target)) return;
      const sel = window.getSelection();
      const text = sel?.toString().trim() ?? "";
      const el = target.closest<HTMLElement>("[data-section]");
      if (!text || !el || !sel?.rangeCount || el.querySelector("textarea")) {
        setFloating(null);
        return;
      }
      const rect = sel.getRangeAt(0).getBoundingClientRect();
      setFloating({ x: rect.left + rect.width / 2, y: rect.top, section: el.dataset.section!, text });
    };
    window.addEventListener("mouseup", onUp);
    return () => window.removeEventListener("mouseup", onUp);
  }, [selectable]);

  const run = async (kind: "draft" | "revise", text: string, sc = scope) => {
    const ctrl = new AbortController();
    abort.current = ctrl;
    setRunning(true);
    setSteps([]);
    setError(null);
    setProposal(null);
    setLive({});
    const upsert = (s: Step) => setSteps((prev) => (prev.some((p) => p.id === s.id) ? prev.map((p) => (p.id === s.id ? s : p)) : [...prev, s]));
    try {
      await streamAgent(
        `/api/cases/${caseNo}/application/${kind}`,
        kind === "draft" ? { instruction: text || null } : { instruction: text, scope: sc ? { section: sc.section, text: sc.text } : null },
        (e) => {
          if (e.type === "step") upsert({ id: e.id, status: e.status, label: e.label });
          else if (e.type === "delta") {
            setWriting(e.section);
            setLive((prev) => ({ ...prev, [e.section]: (prev?.[e.section] ?? "") + e.text }));
          } else if (e.type === "result") {
            setInstruction("");
            void qc.invalidateQueries({ queryKey: ["case", caseNo] });
          } else if (e.type === "proposal") {
            setProposal({ body: e.body, base: e.base_number, instruction: text });
            setDecisions({});
            setInstruction("");
            setScope(null);
          } else if (e.type === "error") setError(e.message);
        },
        ctrl.signal,
      );
    } catch (e) {
      if (ctrl.signal.aborted) upsert({ id: "stopped", status: "done", label: "止めました。書きかけの文章は保存していません" });
      else setError(e instanceof Error ? e.message : "失敗しました");
    } finally {
      setRunning(false);
      setWriting(null);
      setLive(null);
      await qc.invalidateQueries({ queryKey: ["case", caseNo, "application"] });
    }
  };

  const sections: Section[] = useMemo(() => (app ? sectionsOf(app, app.current?.body ?? null) : []), [app]);
  const facts = useMemo(() => new Map((app?.facts ?? []).map((f) => [f.id, f])), [app?.facts]);

  if (appQ.isPending || detail.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-80" />
        <div className="grid gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
          <Skeleton className="h-[60vh] rounded-xl" />
          <Skeleton className="h-[60vh] rounded-xl" />
        </div>
      </div>
    );
  }
  if (appQ.isError) return <ErrorState error={appQ.error} onRetry={() => appQ.refetch()} />;
  if (!app) return null;

  const viewer = !app.can_edit; // 決裁者・依頼者など
  const shown: Body | null = viewer ? (app.submitted?.body ?? app.current?.body ?? null) : (app.current?.body ?? null);
  const version = viewer ? (app.submitted ?? app.current) : app.current;
  const blocks = (version?.open_blocks ?? []) as Issue[];
  const issuesOf = (key: string) => (proposal ? [] : blocks.filter((i) => i.section === key));
  const changed = proposal && shown ? sections.filter((s) => sectionText(proposal.body, s.key) !== sectionText(shown, s.key)).map((s) => s.key) : [];
  const pending = changed.filter((k) => !decisions[k]);

  const commitProposal = async (dec: Record<string, "accepted" | "rejected">) => {
    if (!proposal || !shown) return;
    let body = shown;
    for (const k of changed) if (dec[k] === "accepted") body = withSection(body, k, sectionText(proposal.body, k));
    const accepted = changed.some((k) => dec[k] === "accepted");
    setProposal(null);
    if (accepted) {
      try {
        await actions.saveVersion.mutateAsync({ body, author_kind: "ai", instruction: proposal.instruction, base_number: proposal.base });
      } catch (e) {
        setError(e instanceof Error ? e.message : "保存できませんでした");
      }
    }
  };
  const decide = (k: string, d: "accepted" | "rejected") => {
    const next = { ...decisions, [k]: d };
    setDecisions(next);
    if (changed.every((c) => next[c])) void commitProposal(next);
  };


  const jump = (i: Issue) => {
    const el = docRef.current?.querySelector<HTMLElement>(`[data-section="${CSS.escape(i.section)}"]`);
    el?.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };

  const st = STATUS[app.status];
  const hasDraft = Boolean(app.current);

  return (
    <div className="space-y-4 pb-4">
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2 pt-1">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-[-0.01em] text-ink">購買申請書</h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-2">
            <span className={cx("inline-flex h-6 items-center rounded-full px-2.5 text-xs font-medium", st.tone)}>{st.label}</span>
            <span className="truncate">{detail.data?.title}</span>
            {version && (
              <span className="text-ink-3">
                v{version.number}・{version.author_kind === "ai" ? "AI が作成" : version.author_kind === "template" ? "定型文" : `${version.author_name ?? ""}が修正`}
              </span>
            )}
          </p>
        </div>
        <div className="flex items-center gap-1">
          {!viewer && <VersionsMenu app={app} onRestore={(n) => actions.restore.mutate(n)} disabled={!canEdit || running} />}
          <Button asChild variant="ghost" size="sm">
            <Link to="/cases/$caseNo" params={{ caseNo }}>
              <ArrowLeft className="size-3.5" />
              比較に戻る
            </Link>
          </Button>
        </div>
      </header>

      {app.lock_holder && (
        <div className="flex items-center gap-2 rounded-lg bg-sunken px-4 py-2.5 text-sm text-ink-2">
          <Lock className="size-4" aria-hidden />
          {app.lock_holder}さんが編集中です。いまは読むだけです
        </div>
      )}
      {!viewer && <ReturnBanner app={app} disabled={!canEdit || running} onApply={(c) => void run("revise", `${RETURN_PREFIX}${c}`, null)} />}

      <div className="grid items-start gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
        <aside className="order-2 space-y-4 lg:sticky lg:top-16 lg:order-1 lg:max-h-[calc(100dvh-5rem)] lg:overflow-y-auto lg:pr-1">
          {steps.length > 0 && (
            <section className="rounded-xl bg-panel p-4 shadow-card">
              <h2 className="mb-2 text-xs font-medium text-ink-3">エージェントの手順</h2>
              <AgentSteps steps={steps} />
            </section>
          )}
          {app.route.length > 0 && (
            <section className="rounded-xl bg-panel p-4 shadow-card">
              <h2 className="mb-2 text-xs font-medium text-ink-3">決裁</h2>
              <RoutePanel app={app} />
            </section>
          )}
          <section className="rounded-xl bg-panel p-4 shadow-card">
            <h2 className="mb-2 text-xs font-medium text-ink-3">事実と根拠</h2>
            <p className="mb-3 text-xs text-ink-3">申請書の数字は、この一覧にあるものだけを使います。本文の番号を押すと該当の事実が開きます。</p>
            <FactsPanel app={app} caseNo={caseNo} active={activeFact} onPick={setActiveFact} />
          </section>
        </aside>

        <main className="order-1 min-w-0 space-y-4 lg:order-2">
          <article ref={docRef} aria-label="購買申請書の本文" className="space-y-5 rounded-xl bg-panel p-5 shadow-card sm:p-7">
            <SelectionSummary app={app} />
            {proposal && changed.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 rounded-lg bg-accent-soft px-3.5 py-2.5 text-sm text-accent-ink">
                <PenLine className="size-4 shrink-0" aria-hidden />
                <span className="min-w-0 flex-1 basis-56 truncate" title={proposal.instruction}>
                  {proposalLabel(proposal.instruction)}：{changed.length} か所（あと {pending.length}）
                </span>
                <span className="ml-auto flex shrink-0 gap-1.5">
                  <Button size="sm" variant="primary" onClick={() => void commitProposal(Object.fromEntries(changed.map((k) => [k, "accepted"])))}>
                    <Check className="size-3.5" />
                    すべて採用
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setProposal(null)}>
                    <X className="size-3.5" />
                    すべてやめる
                  </Button>
                </span>
              </div>
            )}
            {proposal && changed.length === 0 && (
              <div className="rounded-lg bg-sunken px-3.5 py-2.5 text-sm text-ink-2">
                直す箇所は見つかりませんでした。
                <button type="button" className="ml-2 underline-offset-2 hover:underline" onClick={() => setProposal(null)}>
                  閉じる
                </button>
              </div>
            )}
            {!shown && !live ? (
              <EmptyDraft app={app} canEdit={canEdit} />
            ) : (
              sections.map((s) => {
                const cur = shown ? sectionText(shown, s.key) : "";
                const streaming = live !== null;
                const text = streaming ? (live[s.key] ?? (writing && !hasDraft ? "" : cur)) : proposal ? sectionText(proposal.body, s.key) : cur;
                return (
                  <SectionBlock
                    key={s.key}
                    section={s}
                    text={text}
                    previous={proposal ? cur : undefined}
                    issues={issuesOf(s.key)}
                    facts={facts}
                    activeFact={activeFact}
                    onCite={setActiveFact}
                    writing={writing === s.key}
                    editable={canEdit && !running && !proposal}
                    decided={decisions[s.key]}
                    onAccept={() => decide(s.key, "accepted")}
                    onReject={() => decide(s.key, "rejected")}
                    onSave={async (t) => {
                      if (!shown || !app.current) return;
                      await actions.saveVersion.mutateAsync({ body: withSection(shown, s.key, t), author_kind: "human", base_number: app.current.number });
                    }}
                  />
                );
              })
            )}
          </article>

          {!viewer && !running && !proposal && (
            <ReadyBar
              app={app}
              blocks={blocks}
              onJump={jump}
              onAck={(i) => actions.acknowledge.mutate(i)}
              onSubmit={() => actions.submit.mutate(undefined, { onError: (e) => setError(e.message) })}
              submitting={actions.submit.isPending}
              stale={Boolean(app.current?.stale)}
              onRedraft={() => void run("draft", instruction)}
              error={error}
            />
          )}
          {viewer && app.status === "pending" && !app.can_approve && (
            <p className="flex items-center gap-2 text-sm text-ink-3">
              <Eye className="size-4" aria-hidden />
              決裁者の番です。承認されるとここに記録されます。
            </p>
          )}

          {!viewer && app.status !== "pending" && app.status !== "approved" && (
            <div className="sticky bottom-3 z-10">
              {error && running === false && !app.current && <p role="alert" className="mb-2 text-sm text-fail-ink">{error}</p>}
              <InstructionBar
                hasDraft={hasDraft}
                running={running}
                scope={scope}
                onClearScope={() => setScope(null)}
                onSend={(t) => void run(hasDraft ? "revise" : "draft", t)}
                onStop={stop}
                presets={presets}
                onSavePreset={(t) => void savePreset(presets, t).then(setPresets)}
                value={instruction}
                onChange={setInstruction}
                disabled={!canEdit}
              />
            </div>
          )}
          {!viewer && app.status === "pending" && (
            <div className="flex items-center gap-3 rounded-xl bg-panel px-4 py-3 text-sm text-ink-2 shadow-card">
              提出しました。決裁者の承認を待っています。
              <Button size="sm" variant="ghost" className="ml-auto" onClick={() => actions.withdraw.mutate()}>
                取り下げて直す
              </Button>
            </div>
          )}
          {app.can_approve && (
            <div className="sticky bottom-3 z-10">
              <ApprovalBar
                sections={sections.map((s) => ({ key: s.key, title: `${s.no} ${s.title}` }))}
                busy={actions.approve.isPending || actions.giveBack.isPending}
                error={(actions.approve.error ?? actions.giveBack.error)?.message ?? null}
                onApprove={() => actions.approve.mutate(null)}
                onReturn={(comment, section) => actions.giveBack.mutate({ comment, targets: section ? [{ section }] : [] })}
              />
            </div>
          )}
        </main>
      </div>

      {floating && (
        <button
          type="button"
          style={{ left: floating.x, top: floating.y - 40 }}
          className="pop fixed z-40 -translate-x-1/2 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-panel shadow-pop"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            const s = sections.find((x) => x.key === floating.section);
            setScope({ section: floating.section, text: floating.text, label: s ? `${s.no} ${s.title}` : floating.section });
            setFloating(null);
            window.getSelection()?.removeAllRanges();
          }}
        >
          ここを直す
        </button>
      )}
    </div>
  );
}

/** まだ下書きがないとき：何が起きるかを 1 行で、必要な理由を並べる。 */
function EmptyDraft({ app, canEdit }: { app: App; canEdit: boolean }) {
  return (
    <div className="py-6 text-center">
      <p className="text-base font-medium text-ink">まだ下書きはありません</p>
      <p className="mx-auto mt-1 max-w-md text-sm text-ink-2">
        {canEdit
          ? "下の欄から「下書きを作る」。エージェントが事実だけを使って理由を書き、数字をすべて照らし合わせます。"
          : "購買担当が申請書を作ると、ここに表示されます。"}
      </p>
      {app.required_reasons.length > 0 && (
        <ul className="mx-auto mt-4 w-fit space-y-1 text-left text-sm text-ink-2">
          {app.required_reasons.map((r) => (
            <li key={r.code}>
              <span className="text-ink-3">{r.article}</span>　{r.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const RETURN_PREFIX = "決裁者の差し戻しコメントを反映して直す：";

/** 案の見出し。差し戻しからの修正は長いコメントを繰り返さない。 */
function proposalLabel(instruction: string): string {
  return instruction.startsWith(RETURN_PREFIX) ? "差し戻しコメントを反映した案" : `「${instruction}」で直した案`;
}
