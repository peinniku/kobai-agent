import { Check, ChevronDown, Lock, Maximize2, Minimize2, PenLine, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateShort, formatNumber } from "@/lib/format";
import { useHighlight } from "../workspace/highlight";
import { type Issue, sectionText } from "./api";
import { SectionBlock, SelectionSummary } from "./DocumentView";
import { AgentSteps, FactsPanel, InstructionBar, IssuesList, ReturnBanner, savePreset, VersionsMenu } from "./Panels";
import { proposalLabel, RETURN_PREFIX, type Session } from "./useApplicationSession";

export const APP_STATUS = {
  none: { label: "未作成", tone: "bg-sunken text-ink-2" },
  drafting: { label: "作成中", tone: "bg-accent-soft text-accent-ink" },
  pending: { label: "承認待ち", tone: "bg-accent text-on-accent" },
  returned: { label: "差し戻し", tone: "bg-warn-soft text-warn-ink" },
  approved: { label: "承認済み", tone: "bg-pass-soft text-pass-ink" },
} as const;

type Floating = { x: number; y: number; section: string; text: string } | null;

/** 選定と申請書のパネル。ワークスペースの右（docked）と、広げた状態（wide）で同じものを使う。 */
export function ApplicationPane({ s, variant, expanded, onToggleExpand }: { s: Session; variant: "docked" | "wide"; expanded: boolean; onToggleExpand: () => void }) {
  const { app } = s;
  const { point } = useHighlight();
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [floating, setFloating] = useState<Floating>(null);
  const [factsOpen, setFactsOpen] = useState(false);
  const docRef = useRef<HTMLElement>(null);
  const jump = (section: string) => {
    const el = docRef.current?.querySelector<HTMLElement>(`[data-section="${CSS.escape(section)}"]`);
    el?.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };

  // 本文の文字を選ぶと「ここを直す」を出す（選んだ範囲だけを直させる）
  const selectable = s.canEdit && !s.running && Boolean(app?.current);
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

  // 直した案が届いたら、最初に変わった欄を見える所へ（パネルが狭いと下に隠れるため）
  const firstChanged = s.changed[0];
  useEffect(() => {
    if (firstChanged) jump(firstChanged);
    // 案が替わったときだけ
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s.proposal]);

  if (!app) return null;
  const cite = (id: string) => {
    setActiveFact(id);
    point(s.facts.get(id) ?? null);
  };
  const hasDraft = Boolean(app.current);
  const st = APP_STATUS[app.status];
  const v = s.version;
  const writingDoc = s.live !== null;
  const showDoc = hasDraft || writingDoc || (s.viewer && app.submitted);
  const editableCase = !s.viewer && app.status !== "pending" && app.status !== "approved";

  return (
    <div className={cx("flex min-h-0 flex-col", variant === "docked" ? "h-full" : "")}>
      {/* 見出し：状態・版・広げる */}
      <header className="flex items-center gap-2 border-b border-line px-4 py-2.5">
        <h2 className="text-sm font-semibold text-ink">{hasDraft || app.submitted ? "購買申請書" : "選定と申請書"}</h2>
        <span className={cx("inline-flex h-5 items-center rounded-full px-2 text-2xs font-medium", st.tone)}>{st.label}</span>
        {v && (
          <span className="truncate text-xs text-ink-3">
            v{v.number}・{v.author_kind === "ai" ? "AI が作成" : v.author_kind === "template" ? "定型文" : `${v.author_name ?? ""}が修正`}
          </span>
        )}
        <div className="ml-auto flex items-center gap-0.5">
          {!s.viewer && <VersionsMenu app={app} onRestore={(n) => s.actions.restore.mutate(n)} disabled={!s.canEdit || s.running} />}
          <span className="hidden lg:contents">
            <Button size="sm" variant="ghost" onClick={onToggleExpand} aria-keyshortcuts="Meta+." title={expanded ? "比較と並べる" : "申請書を広げる"}>
              {expanded ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}
              {expanded ? "比較と並べる" : "広げる"}
            </Button>
          </span>
        </div>
      </header>

      <div className={cx("min-h-0 flex-1 overflow-y-auto overscroll-contain", variant === "wide" ? "px-6 py-5 sm:px-8" : "px-4 py-4")}>
        <div className={cx("space-y-4", variant === "wide" && "mx-auto max-w-3xl")}>
          {app.lock_holder && (
            <div className="flex items-center gap-2 rounded-lg bg-sunken px-3 py-2 text-sm text-ink-2">
              <Lock className="size-4" aria-hidden />
              {app.lock_holder}さんが編集中です。いまは読むだけです
            </div>
          )}
          {!s.viewer && <ReturnBanner app={app} disabled={!s.canEdit || s.running} onApply={(c) => void s.run("revise", `${RETURN_PREFIX}${c}`, null)} />}
          {s.steps.length > 0 && (
            <section aria-label="エージェントの手順" className="rounded-lg bg-panel-2 px-3.5 py-2.5">
              <AgentSteps steps={s.steps} />
            </section>
          )}

          {!showDoc ? (
            <Composer s={s} />
          ) : (
            <article ref={docRef} aria-label="購買申請書の本文" className="space-y-5">
              <SelectionSummary app={app} />
              {s.proposal && s.changed.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 rounded-lg bg-accent-soft px-3.5 py-2.5 text-sm text-accent-ink">
                  <PenLine className="size-4 shrink-0" aria-hidden />
                  <span className="min-w-0 flex-1 basis-40 truncate" title={s.proposal.instruction}>
                    {proposalLabel(s.proposal.instruction)}：{s.changed.length} か所（あと {s.pending.length}）
                  </span>
                  <span className="ml-auto flex shrink-0 gap-1.5">
                    <Button size="sm" variant="primary" onClick={() => void s.acceptAll()}>
                      <Check className="size-3.5" />
                      すべて採用
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => s.setProposal(null)}>
                      <X className="size-3.5" />
                      やめる
                    </Button>
                  </span>
                </div>
              )}
              {s.proposal && s.changed.length === 0 && (
                <div className="rounded-lg bg-sunken px-3.5 py-2.5 text-sm text-ink-2">
                  直す箇所は見つかりませんでした。
                  <button type="button" className="ml-2 underline-offset-2 hover:underline" onClick={() => s.setProposal(null)}>
                    閉じる
                  </button>
                </div>
              )}
              {s.sections.map((sec) => {
                const cur = s.shown ? sectionText(s.shown, sec.key) : "";
                const text = writingDoc ? (s.live?.[sec.key] ?? (s.writing && !hasDraft ? "" : cur)) : s.proposal ? sectionText(s.proposal.body, sec.key) : cur;
                return (
                  <SectionBlock
                    key={sec.key}
                    section={sec}
                    text={text}
                    previous={s.proposal ? cur : undefined}
                    issues={s.proposal ? [] : s.blocks.filter((i) => i.section === sec.key)}
                    facts={s.facts}
                    activeFact={activeFact}
                    onCite={cite}
                    writing={s.writing === sec.key}
                    editable={s.canEdit && !s.running && !s.proposal}
                    decided={s.decisions[sec.key]}
                    onAccept={() => s.decide(sec.key, "accepted")}
                    onReject={() => s.decide(sec.key, "rejected")}
                    onSave={(t) => s.saveSection(sec.key, t)}
                  />
                );
              })}
            </article>
          )}

          {showDoc && !s.viewer && !s.running && !s.proposal && (
            <IssuesList app={app} blocks={s.blocks} onJump={(i: Issue) => jump(i.section)} onAck={(i) => s.actions.acknowledge.mutate(i)} stale={Boolean(app.current?.stale)} onRedraft={() => void s.run("draft", "")} />
          )}
          {s.error && <p role="alert" className="text-sm text-fail-ink">{s.error}</p>}

          {app.facts.length > 0 && (
            <section className="rounded-lg ring-1 ring-line">
              <button type="button" onClick={() => setFactsOpen((o) => !o)} aria-expanded={factsOpen} className="flex w-full items-center gap-2 px-3.5 py-2.5 text-left text-xs font-medium text-ink-2 hover:text-ink">
                事実の一覧（{app.facts.length}）
                <span className="font-normal text-ink-3">申請書の数字はここにあるものだけ</span>
                <ChevronDown className={cx("ml-auto size-3.5 transition-transform duration-200", factsOpen && "rotate-180")} aria-hidden />
              </button>
              {factsOpen && (
                <div className="border-t border-line px-2 py-3">
                  <FactsPanel app={app} caseNo={s.caseNo} active={activeFact} onPick={cite} />
                </div>
              )}
            </section>
          )}
        </div>
      </div>

      {/* 指示欄（下書きの後）：パネルの下に固定 */}
      {hasDraft && editableCase && (
        <div className="border-t border-line bg-panel px-3 py-2.5">
          <InstructionBar
            hasDraft
            running={s.running}
            scope={s.scope}
            onClearScope={() => s.setScope(null)}
            onSend={(t) => void s.run("revise", t)}
            onStop={s.stop}
            presets={s.presets}
            onSavePreset={(t) => void savePreset(s.presets, t).then(s.setPresets)}
            value={s.instruction}
            onChange={s.setInstruction}
            disabled={!s.canEdit}
            flat
          />
        </div>
      )}

      {floating && (
        <button
          type="button"
          style={{ left: floating.x, top: floating.y - 40 }}
          className="pop fixed z-40 -translate-x-1/2 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-panel shadow-pop"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            const sec = s.sections.find((x) => x.key === floating.section);
            s.setScope({ section: floating.section, text: floating.text, label: sec ? `${sec.no} ${sec.title}` : floating.section });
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

/** 下書きの前：選んだ会社の要約、申請書に要る理由、エージェントに伝える補足。 */
function Composer({ s }: { s: Session }) {
  const app = s.app!;
  const sel = app.selection;
  if (!sel.quote_id) {
    return (
      <p className="py-6 text-center text-sm text-ink-2">
        発注先に選べる見積がまだありません。見積がそろうと、ここで申請書を作れます。
      </p>
    );
  }
  const judgment = app.required_reasons.filter((r) => r.needs_judgment);
  return (
    <div className="space-y-4">
      <section className="rounded-lg bg-panel-2 px-4 py-3.5">
        <div className="text-xs text-ink-3">発注先</div>
        <div className="mt-0.5 text-base font-semibold text-ink">
          {sel.supplier_name}
          {!sel.recommended && <span className="ml-2 text-xs font-normal text-accent-ink">推薦と異なる選択</span>}
        </div>
        <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
          <div>
            <dt className="text-xs text-ink-3">総調達コスト</dt>
            <dd className="num font-semibold text-ink">{sel.total != null ? `${formatNumber(sel.total)}円` : "—"}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-3">着荷予定</dt>
            <dd className="num font-semibold text-ink">{sel.arrival ? formatDateShort(sel.arrival) : "—"}</dd>
          </div>
          <div className="col-span-2">
            <dt className="text-xs text-ink-3">決裁</dt>
            <dd className="text-ink">{app.route.map((r) => `${r.title}（${r.approver_name}）`).join(" → ") || "—"}</dd>
          </div>
        </dl>
      </section>

      <section>
        <h3 className="text-sm font-semibold text-ink">申請書に書くこと</h3>
        <ul className="mt-2 space-y-1.5 text-sm text-ink-2">
          <li className="flex gap-2">
            <Check className="mt-0.5 size-3.5 shrink-0 text-ink-3" aria-hidden />
            選定理由と、ほかの見積を選ばなかった理由（エージェントが比較から書きます）
          </li>
          {app.required_reasons.map((r) => (
            <li key={r.code} className="flex gap-2">
              <VerdictGlyph verdict="warn" size={14} className="mt-[3px]" />
              <span>
                {r.article}：{r.label}
              </span>
            </li>
          ))}
        </ul>
        {judgment.length > 0 && (
          <p className="mt-2 rounded-md bg-warn-soft px-3 py-2 text-xs leading-5 text-warn-ink">
            {judgment.map((r) => r.article).join("・")}の「それでもこの発注でよい理由」は、システムには分かりません。下の補足に書いておくと、エージェントが申請書の文章にします。
          </p>
        )}
      </section>

      {s.canEdit && (
        <section>
          <label htmlFor="draft-note" className="text-sm font-semibold text-ink">
            エージェントに伝える補足 <span className="font-normal text-ink-3">（任意）</span>
          </label>
          <p className="mt-0.5 text-xs text-ink-3">システムが知らない事情や判断の理由。日本語でなくても構いません。申請書の日本語に直して組み込みます。</p>
          <textarea
            id="draft-note"
            rows={3}
            value={s.instruction}
            onChange={(e) => s.setInstruction(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !s.running) void s.run("draft", s.instruction.trim());
            }}
            placeholder="例：これまで何度も発注していて品質が安定している／既設の機種とそろえる必要がある"
            className="mt-2 w-full resize-none rounded-lg border border-line-2 bg-panel px-3 py-2 text-sm leading-6 text-ink outline-none placeholder:text-ink-3 focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
          />
          <p className="mt-1 text-xs text-ink-3">書き終えたら、下のバーの「下書きを作る」で始めます（⌘↵ でも）。</p>
        </section>
      )}
    </div>
  );
}
