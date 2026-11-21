import { Check, ChevronDown, Lock, Maximize2, Minimize2, PenLine, X } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState, ViewTransition } from "react";
import { Button } from "@/components/ui/Button";
import { Segmented } from "@/components/ui/Segmented";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateShort, formatNumber } from "@/lib/format";
import { useHighlight } from "../workspace/highlight";
import { type Body, type Issue, sectionText } from "./api";
import { type Section, SectionBlock, SelectionSummary } from "./DocumentView";
import { AgentSteps, FactsPanel, InstructionBar, IssuesList, ReturnBanner, RoutePanel, savePreset, VersionsMenu } from "./Panels";
import { useLiveCursor } from "./stream";
import { proposalLabel, type Session } from "./useApplicationSession";

export const APP_STATUS = {
  none: { label: "未作成", tone: "bg-sunken text-ink-2" },
  drafting: { label: "作成中", tone: "bg-accent-soft text-accent-ink" },
  pending: { label: "承認待ち", tone: "bg-accent text-on-accent" },
  returned: { label: "差し戻し", tone: "bg-warn-soft text-warn-ink" },
  approved: { label: "承認済み", tone: "bg-pass-soft text-pass-ink" },
} as const;

type Floating = { x: number; y: number; section: string; text: string } | null;

const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const CITE = /\[\[(F\d+)\]\]/g;
function citedIn(body: Body | null, sections: Section[]): Set<string> {
  const out = new Set<string>();
  if (!body) return out;
  for (const s of sections) for (const m of sectionText(body, s.key).matchAll(CITE)) out.add(m[1]!);
  return out;
}

/** 選定と申請書のパネル。
 *  docked：ワークスペースの右。本文と、その下に事実の一覧（開閉）。
 *  wide：机のように広げる。左に欄の目次と決裁ルート、中央に本文、右に根拠（事実の一覧）と比較を並べ、
 *        本文の数字を根拠と見比べながら書く・直す。 */
export function ApplicationPane({ s, variant, expanded, onToggleExpand, compare, chart }: {
  s: Session;
  variant: "docked" | "wide";
  expanded: boolean;
  onToggleExpand: () => void;
  compare?: ReactNode; // 広げたときの右の「比較」
  chart?: ReactNode; // 下書きの前に見せる「コストと納期」の図
}) {
  const { app } = s;
  const { point } = useHighlight();
  const [activeFact, setActiveFact] = useState<string | null>(null);
  const [floating, setFloating] = useState<Floating>(null);
  const [factsOpen, setFactsOpen] = useState(false);
  const [rail, setRail] = useState<"facts" | "compare">("facts");
  const [settled, setSettled] = useState<string[]>([]);
  const [inView, setInView] = useState<string | null>(null);
  const docRef = useRef<HTMLElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const wide = variant === "wide";
  const jump = (section: string) => {
    const el = docRef.current?.querySelector<HTMLElement>(`[data-section="${CSS.escape(section)}"]`);
    el?.scrollIntoView({ block: "center", behavior: reduceMotion() ? "auto" : "smooth" });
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

  // 書いている間は、キャレットを見える高さに保つように本文を送る。自分でスクロールしたら追わない
  useEffect(() => {
    const el = scroller.current;
    if (!s.streaming || !el) return;
    let follow = true;
    let raf = 0;
    const stop = () => (follow = false);
    el.addEventListener("wheel", stop, { passive: true });
    el.addEventListener("touchmove", stop, { passive: true });
    const frame = () => {
      const caret = el.querySelector<HTMLElement>("[data-caret]");
      if (follow && caret) {
        const box = el.getBoundingClientRect();
        const over = caret.getBoundingClientRect().bottom - box.top - box.height * 0.62;
        if (over > 1) el.scrollTop += reduceMotion() ? over : Math.max(1, over * 0.14);
      }
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      el.removeEventListener("wheel", stop);
      el.removeEventListener("touchmove", stop);
    };
  }, [s.streaming]);

  // 広げたとき：いま読んでいる欄を目次で示す
  const sectionKeys = s.sections.map((x) => x.key).join("|");
  useEffect(() => {
    const root = scroller.current;
    if (!wide || !root || !docRef.current) return;
    const io = new IntersectionObserver(
      (entries) => {
        const top = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
        if (top) setInView((top.target as HTMLElement).dataset.section ?? null);
      },
      { root, rootMargin: "0px 0px -55% 0px" },
    );
    docRef.current.querySelectorAll("[data-section]").forEach((n) => io.observe(n));
    return () => io.disconnect();
  }, [wide, sectionKeys, app?.current?.number, s.streaming]);

  const cited = useMemo(() => citedIn(s.proposal?.body ?? s.shown, s.sections), [s.proposal, s.shown, s.sections]);

  if (!app) return null;
  const cite = (id: string) => {
    setActiveFact(id);
    point(s.facts.get(id) ?? null);
    if (wide) setRail("facts");
  };
  const settle = (keys: string[]) => {
    setSettled(keys);
    window.setTimeout(() => setSettled([]), 1300);
  };
  const hasDraft = Boolean(app.current);
  // 初めての下書きを書いている間は「作成中」（保存される前でも、いま何が起きているかを示す）
  const st = APP_STATUS[s.streaming && app.status === "none" ? "drafting" : app.status];
  const v = s.version;
  const showDoc = hasDraft || s.streaming || (s.viewer && app.submitted);
  const editableCase = !s.viewer && app.status !== "pending" && app.status !== "approved";

  const doc = !showDoc ? (
    <Composer s={s} chart={chart} />
  ) : (
    <article ref={docRef} aria-label="購買申請書の本文" className="appear space-y-5">
      <ViewTransition name="selection-card">
        <SelectionSummary app={app} />
      </ViewTransition>
      {s.proposal && !s.streaming && s.changed.length > 0 && (
        <div className="reveal flex flex-wrap items-center gap-2 rounded-lg bg-accent-soft px-3.5 py-2.5 text-sm text-accent-ink">
          <PenLine className="size-4 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1 basis-40 truncate" title={s.proposal.instruction}>
            {proposalLabel(s.proposal.instruction)}：{s.changed.length} か所（あと {s.pending.length}）
          </span>
          <span className="ml-auto flex shrink-0 gap-1.5">
            <Button
              size="sm"
              variant="primary"
              onClick={() => {
                settle(s.changed);
                void s.acceptAll();
              }}
            >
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
      {s.proposal && !s.streaming && s.changed.length === 0 && (
        <div className="reveal rounded-lg bg-sunken px-3.5 py-2.5 text-sm text-ink-2">
          直す箇所は見つかりませんでした。
          <button type="button" className="ml-2 underline-offset-2 hover:underline" onClick={() => s.setProposal(null)}>
            閉じる
          </button>
        </div>
      )}
      {s.sections.map((sec) => {
        const cur = s.shown ? sectionText(s.shown, sec.key) : "";
        // 書いている間：まだ届いていない欄は、初めての下書きなら空、直しなら今の本文
        const text = s.streaming ? (hasDraft ? cur : "") : s.proposal ? sectionText(s.proposal.body, sec.key) : cur;
        return (
          <div key={sec.key} className={cx("-mx-2 rounded-lg px-2", settled.includes(sec.key) && "settle")}>
            <SectionBlock
              section={sec}
              text={text}
              previous={s.proposal && !s.streaming ? cur : undefined}
              issues={s.proposal ? [] : s.blocks.filter((i) => i.section === sec.key)}
              facts={s.facts}
              activeFact={activeFact}
              onCite={cite}
              writing={s.writing === sec.key}
              live={s.live}
              streaming={s.streaming}
              editable={s.canEdit && !s.running && !s.proposal}
              decided={s.decisions[sec.key]}
              onAccept={() => {
                settle([sec.key]);
                s.decide(sec.key, "accepted");
              }}
              onReject={() => s.decide(sec.key, "rejected")}
              onSave={async (t) => {
                await s.saveSection(sec.key, t);
                settle([sec.key]);
              }}
            />
          </div>
        );
      })}
    </article>
  );

  const issues = showDoc && !s.viewer && !s.running && !s.proposal && (
    <IssuesList app={app} blocks={s.blocks} onJump={(i: Issue) => jump(i.section)} onAck={(i) => s.actions.acknowledge.mutate(i)} stale={Boolean(app.current?.stale)} onRedraft={() => void s.run("draft", "")} />
  );

  const instruction = hasDraft && editableCase && (
    <div className={cx("border-t border-line bg-panel py-2.5", wide ? "px-6 sm:px-8" : "px-3")}>
      <div className={cx(wide && "max-w-[46rem]")}>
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
    </div>
  );

  const header = (
    <header className="flex items-center gap-2 border-b border-line px-4 py-2.5">
      <h2 className="text-sm font-semibold text-ink">{hasDraft || app.submitted ? "購買申請書" : "選定と申請書"}</h2>
      <span key={app.status} className={cx("swap-in inline-flex h-5 items-center rounded-full px-2 text-2xs font-medium", st.tone)}>
        {st.label}
      </span>
      {v && (
        <span key={v.number} className="swap-in truncate text-xs text-ink-3">
          v{v.number}・{v.author_kind === "ai" ? "AI が作成" : v.author_kind === "template" ? "定型文" : `${v.author_name ?? ""}が修正`}
        </span>
      )}
      <div className="ml-auto flex items-center gap-0.5">
        {!s.viewer && <VersionsMenu app={app} onRestore={(n) => s.actions.restore.mutate(n)} disabled={!s.canEdit || s.running} />}
        <span className="hidden lg:contents">
          <Button size="sm" variant="ghost" onClick={onToggleExpand} aria-keyshortcuts="Meta+." title={expanded ? "比較と並べる（⌘.）" : "根拠と並べて広げる（⌘.）"}>
            {expanded ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}
            {expanded ? "比較と並べる" : "広げる"}
          </Button>
        </span>
      </div>
    </header>
  );

  const top = (
    <>
      {app.lock_holder && !s.viewer && (
        <div className="flex items-center gap-2 rounded-lg bg-sunken px-3 py-2 text-sm text-ink-2">
          <Lock className="size-4" aria-hidden />
          {app.lock_holder}さんが編集中です。いまは読むだけです
        </div>
      )}
      {!s.viewer && <ReturnBanner app={app} />}
      {/* 手順は、書いている間と、案を確かめている間・止めたときだけ（済んだら結果そのものを見せる） */}
      {s.steps.length > 0 && (s.running || Boolean(s.proposal) || s.steps.some((x) => x.id === "stopped")) && (
        <section aria-label="エージェントの手順" className="reveal rounded-lg bg-panel-2 px-3.5 py-2.5">
          <AgentSteps steps={s.steps} />
        </section>
      )}
    </>
  );

  const floatingButton = floating && (
    <button
      type="button"
      style={{ left: floating.x, top: floating.y - 40 }}
      className="pop fixed z-40 -translate-x-1/2 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-panel shadow-pop"
      onMouseDown={(e) => e.preventDefault()}
      onClick={() => {
        const sec = s.sections.find((x) => x.key === floating.section);
        s.setScope({ section: floating.section, text: floating.text, label: sec ? sec.title : floating.section });
        setFloating(null);
        window.getSelection()?.removeAllRanges();
      }}
    >
      ここを直す
    </button>
  );

  if (wide) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        {header}
        <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_320px] xl:grid-cols-[208px_minmax(0,1fr)_340px]">
          {/* 目次と決裁ルート */}
          <nav aria-label="申請書の欄" className="hidden min-h-0 overflow-y-auto border-r border-line px-3 py-5 xl:block">
            <Outline s={s} inView={inView} onJump={jump} />
            {app.route.length > 0 && (
              <div className="mt-6 px-2">
                <h3 className="mb-2 text-xs font-medium text-ink-3">決裁</h3>
                <RoutePanel app={app} />
              </div>
            )}
          </nav>

          {/* 本文 */}
          <div className="flex min-h-0 flex-col">
            <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-6 py-5 sm:px-8">
              <div className="max-w-[46rem] space-y-4">
                {top}
                {doc}
                {issues}
                {s.error && <p role="alert" className="text-sm text-fail-ink">{s.error}</p>}
              </div>
            </div>
            {instruction}
          </div>

          {/* 根拠と比較 */}
          <aside aria-label="根拠" className="flex min-h-0 flex-col border-l border-line bg-panel-2/60">
            <div className="flex items-center gap-2 px-4 pt-3 pb-2">
              <Segmented
                label="右の表示"
                value={rail}
                onChange={setRail}
                options={[
                  { value: "facts", label: `根拠（${app.facts.length}）` },
                  ...(compare ? [{ value: "compare" as const, label: "比較" }] : []),
                ]}
              />
              {rail === "facts" && cited.size > 0 && <span className="ml-auto text-2xs text-ink-3">本文で使用 {cited.size}</span>}
            </div>
            <div key={rail} className="appear min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-4">
              {rail === "facts" ? (
                app.facts.length ? (
                  <>
                    <p className="px-2 pb-2 text-xs leading-5 text-ink-3">申請書の数字・日付・社名は、ここにあるものだけです。本文の番号を押すと、その事実が開きます。</p>
                    <FactsPanel app={app} caseNo={s.caseNo} active={activeFact} onPick={cite} cited={cited} />
                  </>
                ) : (
                  <p className="px-2 py-6 text-center text-sm text-ink-3">下書きを作ると、エージェントが使う事実がここに並びます</p>
                )
              ) : (
                <div className="px-2">{compare}</div>
              )}
            </div>
          </aside>
        </div>
        {floatingButton}
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {header}
      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4">
        <div className="space-y-4">
          {top}
          {doc}
          {issues}
          {s.error && <p role="alert" className="text-sm text-fail-ink">{s.error}</p>}

          {app.facts.length > 0 && (
            <section className="rounded-lg ring-1 ring-line">
              <button type="button" onClick={() => setFactsOpen((o) => !o)} aria-expanded={factsOpen} className="flex w-full items-center gap-2 px-3.5 py-2.5 text-left text-xs font-medium text-ink-2 hover:text-ink">
                事実の一覧（{app.facts.length}）
                <span className="font-normal text-ink-3">申請書の数字はここにあるものだけ</span>
                <ChevronDown className={cx("ml-auto size-3.5 transition-transform duration-200", factsOpen && "rotate-180")} aria-hidden />
              </button>
              {/* 高さ 0 から中身の高さへ開く（grid の行で） */}
              <div className={cx("grid transition-[grid-template-rows] duration-300 ease-[var(--ease-out)]", factsOpen ? "grid-rows-[1fr]" : "grid-rows-[0fr]")} inert={!factsOpen}>
                <div className="min-h-0 overflow-hidden">
                  <div className="border-t border-line px-2 py-3">
                    <FactsPanel app={app} caseNo={s.caseNo} active={activeFact} onPick={cite} cited={cited} />
                  </div>
                </div>
              </div>
            </section>
          )}
        </div>
      </div>
      {instruction}
      {floatingButton}
    </div>
  );
}

/** 広げたときの目次：欄ごとの状態（書いている・理由が要る・直した案がある・済み）と、いま読んでいる欄。 */
function Outline({ s, inView, onJump }: { s: Session; inView: string | null; onJump: (key: string) => void }) {
  const cursor = useLiveCursor(s.streaming ? s.live : null);
  return (
    <ol className="space-y-0.5">
      {s.sections.map((sec) => {
        const writing = s.streaming && cursor === sec.key;
        const blocked = !s.proposal && s.blocks.some((i) => i.section === sec.key);
        const changed = s.changed.includes(sec.key) && !s.decisions[sec.key];
        const empty = !s.streaming && !(s.shown && sectionText(s.shown, sec.key));
        const here = inView === sec.key;
        return (
          <li key={sec.key}>
            <button
              type="button"
              onClick={() => onJump(sec.key)}
              aria-current={here ? "location" : undefined}
              className={cx(
                "flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left text-[13px] leading-5 transition-colors duration-200",
                here ? "bg-panel text-ink shadow-card" : "text-ink-2 hover:bg-sunken hover:text-ink",
              )}
            >
              <span className="mt-[3px] grid size-3.5 shrink-0 place-items-center" aria-hidden>
                {writing ? (
                  <span className="size-2 animate-pulse rounded-full bg-accent" />
                ) : blocked ? (
                  <VerdictGlyph verdict="warn" size={13} />
                ) : changed ? (
                  <span className="size-2 rounded-full bg-accent" />
                ) : empty ? (
                  <span className="size-2 rounded-full ring-1 ring-line-2" />
                ) : (
                  <Check className="size-3 text-ink-3" strokeWidth={2.5} />
                )}
              </span>
              <span className="min-w-0">
                {sec.title}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** 下書きの前：選んだ会社の要約、申請書に要る理由、エージェントに伝える補足。 */
function Composer({ s, chart }: { s: Session; chart?: ReactNode }) {
  const app = s.app!;
  const sel = app.selection;
  // 依頼者・決裁者など書かない人には、購買担当の作業の案内は見せない
  if (s.viewer && sel.quote_id) {
    return (
      <div className="space-y-3">
        <section className="rounded-lg bg-panel-2 px-4 py-3.5">
          <div className="text-xs text-ink-3">推薦</div>
          <div className="mt-0.5 text-base font-semibold text-ink">{sel.supplier_name}</div>
          <div className="num mt-1 text-sm text-ink-2">
            {sel.total != null && `${formatNumber(sel.total)}円`}
            {sel.arrival && `・着荷 ${formatDateShort(sel.arrival)}`}
          </div>
        </section>
        <p className="text-sm text-ink-2">購買担当が申請書を作ると、ここに表示されます。</p>
      </div>
    );
  }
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
      {/* 下書きを始めると、この要約が申請書の「一 選定の内容」へ形を変えてつながる */}
      <ViewTransition name="selection-card">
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
      </ViewTransition>

      {/* 推薦が、予算と希望納期に対してどこにあるか。書く前に位置関係を見る */}
      {chart && (
        <section aria-label="コストと納期" className="rounded-lg bg-panel-2 px-3 pt-3 pb-1">
          <h3 className="px-1 text-xs font-medium text-ink-2">コストと納期</h3>
          {chart}
        </section>
      )}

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
              <span title={r.article}>{r.label}</span>
            </li>
          ))}
        </ul>
        {judgment.length > 0 && (
          <p className="mt-2 rounded-md bg-warn-soft px-3 py-2 text-xs leading-5 text-warn-ink">
            {judgment.map((r) => `「${r.label}」`).join("")}は、それでもこの発注でよいという人の判断なので、システムには書けません。下の補足に書いておくと、エージェントが申請書の文章にします。
          </p>
        )}
      </section>

      {!s.canEdit && app.is_owner && (
        <p className="rounded-md bg-sunken px-3 py-2 text-xs leading-5 text-ink-2">仕入先への照会の回答がそろうと、下書きを作れます。推薦が変わることがあるためです。</p>
      )}
      {s.canEdit && (
        <section>
          <label htmlFor="draft-note" className="text-sm font-semibold text-ink">
            エージェントに伝える補足 <span className="font-normal text-ink-3">（任意）</span>
          </label>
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
          <p className="mt-1 text-xs text-ink-3">日本語でなくても構いません・⌘↵ で下書きを作る</p>
        </section>
      )}
    </div>
  );
}
