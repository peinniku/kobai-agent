import { Link } from "@tanstack/react-router";
import { ArrowUp, Check, ChevronDown, CircleStop, History, LoaderCircle, RotateCcw, Sparkles, X } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";
import type { App, Fact, Issue } from "./api";

const shortName = (n: string) => n.replace(/(株式会社|合同会社|有限会社)/g, "").trim();
export const DEFAULT_CHIPS = ["簡潔に", "納期の根拠を先に", "です・ます調で", "非選定理由は 1 文で"];

// ---- 事実 ----------------------------------------------------------------------------

/** 事実の一覧（左）。本文の番号を押すと、ここの事実が開いて、比較表・原本へたどれる。 */
export function FactsPanel({ app, caseNo, active, onPick }: { app: App; caseNo: string; active: string | null; onPick: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!active) return;
    const el = box.current?.querySelector<HTMLElement>(`[data-fact="${active}"]`);
    el?.scrollIntoView({ block: "nearest", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [active]);
  const chosen = app.selection.quote_id;
  const groups: { title: string; facts: Fact[] }[] = [
    { title: "依頼", facts: app.facts.filter((f) => !f.quote_id && !f.key.startsWith("case.") && f.key !== "decision") },
    { title: `選定先：${shortName(app.suppliers[chosen ?? ""] ?? "—")}`, facts: app.facts.filter((f) => f.quote_id === chosen || (f.key.startsWith("chosen.") && !f.quote_id)) },
    ...Object.entries(app.suppliers)
      .filter(([q]) => q !== chosen)
      .map(([q, name]) => ({ title: shortName(name), facts: app.facts.filter((f) => f.quote_id === q && f.key !== "cheapest") })),
    { title: "案件全体", facts: app.facts.filter((f) => f.key.startsWith("case.") || f.key === "decision" || f.key === "cheapest") },
  ].filter((g) => g.facts.length);

  return (
    <div ref={box} className="space-y-4">
      {groups.map((g) => (
        <section key={g.title}>
          <h3 className="mb-1 text-xs font-medium text-ink-3">{g.title}</h3>
          <ul className="space-y-0.5">
            {g.facts.map((f) => (
              <li key={f.id}>
                <button
                  type="button"
                  data-fact={f.id}
                  onClick={() => onPick(f.id)}
                  className={cx(
                    "flex w-full gap-2 rounded-md px-2 py-1.5 text-left text-[13px] leading-5 transition-colors duration-150",
                    active === f.id ? "bg-accent-soft text-ink" : "text-ink-2 hover:bg-sunken",
                  )}
                >
                  <span className={cx("num mt-px shrink-0 text-[11px] font-semibold", active === f.id ? "text-accent-ink" : "text-ink-3")}>{f.id}</span>
                  <span className="min-w-0">{f.text}</span>
                </button>
                {active === f.id && f.quote_id && (
                  <Link
                    to="/cases/$caseNo/quotes/$key"
                    params={{ caseNo, key: f.quote_id }}
                    className="mt-0.5 ml-8 inline-block text-xs text-accent-ink hover:underline"
                  >
                    この見積の原本と読み取りを見る
                  </Link>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

// ---- エージェントの手順 -------------------------------------------------------------------

export type Step = { id: string; status: "running" | "done"; label: string };

export function AgentSteps({ steps }: { steps: Step[] }) {
  if (!steps.length) return null;
  return (
    <ol aria-live="polite" className="space-y-1">
      {steps.map((s) => (
        <li key={s.id} className="fade-in flex items-start gap-2 text-[13px] leading-5 text-ink-2">
          {s.status === "running" ? (
            <LoaderCircle className="mt-0.5 size-3.5 shrink-0 animate-spin text-accent-ink" aria-hidden />
          ) : (
            <Check className="mt-0.5 size-3.5 shrink-0 text-ink-3" aria-hidden />
          )}
          <span className={s.status === "running" ? "text-ink" : undefined}>{s.label}</span>
        </li>
      ))}
    </ol>
  );
}

// ---- 指示欄 ----------------------------------------------------------------------------

/** 下の指示欄。起草の前は「下書きを作る」、後は「直す」。⌘↵ で送る、Esc で止める。 */
export function InstructionBar({ hasDraft, running, scope, onClearScope, onSend, onStop, presets, onSavePreset, value, onChange, disabled }: {
  hasDraft: boolean;
  running: boolean;
  scope: { section: string; text: string; label: string } | null;
  onClearScope: () => void;
  onSend: (text: string) => void;
  onStop: () => void;
  presets: string[];
  onSavePreset: (text: string) => void;
  value: string;
  onChange: (v: string) => void;
  disabled: boolean;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (el) {
      el.style.height = "auto";
      el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
    }
  }, [value]);
  useEffect(() => {
    if (scope) ref.current?.focus();
  }, [scope]);
  const chips = [...new Set([...presets, ...DEFAULT_CHIPS])].slice(0, 6);
  const send = () => {
    if (running || disabled) return;
    if (hasDraft && !value.trim()) return;
    onSend(value.trim());
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      send();
    }
    if (e.key === "Escape" && running) onStop();
  };
  const add = (c: string) => onChange(value.includes(c) ? value : value ? `${value}。${c}` : c);

  return (
    <div className="rounded-xl bg-panel shadow-lift ring-1 ring-line">
      {scope && (
        <div className="flex items-center gap-2 border-b border-line px-3.5 py-2 text-xs text-ink-2">
          <span className="min-w-0 truncate">
            直す範囲：{scope.label}
            {scope.text && <span className="text-ink">「{scope.text.slice(0, 40)}{scope.text.length > 40 ? "…" : ""}」</span>}
          </span>
          <button type="button" onClick={onClearScope} aria-label="範囲の指定をやめる" className="ml-auto rounded p-0.5 text-ink-3 hover:bg-sunken hover:text-ink">
            <X className="size-3.5" />
          </button>
        </div>
      )}
      <div className="flex items-end gap-2 px-3 py-2.5">
        <textarea
          ref={ref}
          rows={1}
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKey}
          placeholder={hasDraft ? "直してほしいことを書く（例：保証の違いも比べて）" : "書くときの指示（任意。例：納期の根拠を先に）"}
          aria-label={hasDraft ? "直す指示" : "書くときの指示"}
          className="min-h-9 flex-1 resize-none bg-transparent px-1 py-1.5 text-sm leading-6 text-ink outline-none placeholder:text-ink-3 disabled:opacity-60"
        />
        {running ? (
          <Button onClick={onStop} aria-keyshortcuts="Escape">
            <CircleStop className="size-4" />
            止める
          </Button>
        ) : hasDraft ? (
          <Button variant="primary" onClick={send} disabled={disabled || !value.trim()} aria-keyshortcuts="Meta+Enter">
            <ArrowUp className="size-4" />
            直す
          </Button>
        ) : (
          <Button variant="primary" onClick={send} disabled={disabled} aria-keyshortcuts="Meta+Enter">
            <Sparkles className="size-4" />
            下書きを作る
          </Button>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 px-3 pb-2.5">
        {chips.map((c) => (
          <button
            key={c}
            type="button"
            disabled={disabled || running}
            onClick={() => add(c)}
            className="press h-6 rounded-full bg-sunken px-2.5 text-xs text-ink-2 transition-colors duration-150 hover:bg-accent-soft hover:text-accent-ink disabled:opacity-50"
          >
            {c}
          </button>
        ))}
        {value.trim() && !presets.includes(value.trim()) && (
          <button type="button" onClick={() => onSavePreset(value.trim())} className="ml-auto text-xs text-ink-3 hover:text-ink hover:underline">
            定番として保存
          </button>
        )}
        <span className="ml-auto hidden text-2xs text-ink-3 sm:inline">⌘↵ で送る・Esc で止める</span>
      </div>
    </div>
  );
}

export async function savePreset(current: string[], text: string): Promise<string[]> {
  const r = await api.PUT("/api/me/presets", { body: { instructions: [text, ...current.filter((x) => x !== text)] } });
  return r.data ?? current;
}

// ---- 提出の前に ------------------------------------------------------------------------

export function ReadyBar({ app, blocks, onJump, onAck, onSubmit, submitting, stale, onRedraft, error }: {
  app: App;
  blocks: Issue[];
  onJump: (i: Issue) => void;
  onAck: (i: Issue) => void;
  onSubmit: () => void;
  submitting: boolean;
  stale: boolean;
  onRedraft: () => void;
  error: string | null;
}) {
  if (!app.current) return null;
  return (
    <section aria-label="提出の前に" className="rounded-xl bg-panel px-4 py-3 shadow-card">
      {stale && (
        <div className="mb-2 flex flex-wrap items-center gap-2 text-sm text-warn-ink">
          <VerdictGlyph verdict="warn" size={14} />
          書いた後に、見積や発注先の選択が変わりました。
          <button type="button" className="font-medium underline-offset-2 hover:underline" onClick={onRedraft}>
            いまの事実で書き直す
          </button>
        </div>
      )}
      {blocks.length ? (
        <div>
          <div className="text-sm font-medium text-ink">提出の前に確かめる箇所が {blocks.length} か所あります</div>
          <ul className="mt-1.5 space-y-1.5">
            {blocks.map((i, n) => (
              <li key={n} className="flex flex-wrap items-start gap-x-3 gap-y-1 text-sm">
                <button type="button" onClick={() => onJump(i)} className="flex min-w-0 items-start gap-1.5 text-left text-warn-ink hover:underline">
                  <VerdictGlyph verdict="warn" size={13} className="mt-[3px]" />
                  <span>
                    {i.message}
                    {i.hint && <span className="block text-xs text-ink-3">近い事実：{i.hint}</span>}
                    {i.kind === "reason" && i.span?.startsWith("【") && (
                      <span className="block text-xs text-ink-3">本文を直接直すか、下の欄に理由を書くとエージェントが文章に整えます</span>
                    )}
                  </span>
                </button>
                {ACKNOWLEDGEABLE.has(i.kind) ? (
                  <button type="button" onClick={() => onAck(i)} className="ml-auto shrink-0 text-xs text-ink-3 hover:text-ink hover:underline">
                    根拠を確かめたので提出する
                  </button>
                ) : (
                  <button type="button" onClick={() => onJump(i)} className="ml-auto shrink-0 text-xs text-ink-3 hover:text-ink hover:underline">
                    本文に書く
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-sm text-ink">
            <VerdictGlyph verdict="pass" size={15} />
            数字と社名はすべて事実と一致しています。提出できます
          </div>
          <Button variant="primary" className="ml-auto" onClick={onSubmit} disabled={submitting || stale}>
            {submitting && <LoaderCircle className="size-4 animate-spin" />}
            {app.status === "returned" ? "直して再提出する" : `${app.route.map((r) => r.title).join(" → ")}に提出する`}
          </Button>
        </div>
      )}
      {app.current.acknowledged.length > 0 && (
        <p className="mt-2 text-xs text-ink-3">
          確認済みにした箇所：{app.current.acknowledged.map((a) => `${a.span ?? a.message}（${a.by}）`).join("、")}
        </p>
      )}
      {error && <p role="alert" className="mt-2 text-xs text-fail-ink">{error}</p>}
    </section>
  );
}

// ---- 差し戻し・決裁 ----------------------------------------------------------------------

export function ReturnBanner({ app, onApply, disabled }: { app: App; onApply: (comment: string) => void; disabled: boolean }) {
  const r = app.last_return;
  if (!r) return null;
  return (
    <section className="rounded-xl bg-warn-soft px-4 py-3">
      <div className="flex flex-wrap items-center gap-2 text-sm font-semibold text-warn-ink">
        <RotateCcw className="size-4" aria-hidden />
        {r.by}さんから差し戻されました
        <span className="text-xs font-normal">{formatDateTime(r.at)}</span>
      </div>
      <p className="mt-1 text-sm text-ink">「{r.comment}」</p>
      <Button size="sm" variant="primary" className="mt-2" onClick={() => onApply(r.comment)} disabled={disabled}>
        <Sparkles className="size-3.5" />
        コメントを反映して直す
      </Button>
    </section>
  );
}

export function RoutePanel({ app }: { app: App }) {
  if (!app.route.length) return null;
  return (
    <ol className="space-y-2">
      {app.route.map((r, i) => (
        <li key={i} className="flex items-start gap-2.5 text-[13px]">
          <span
            className={cx(
              "mt-1 size-2.5 shrink-0 rounded-full",
              r.state === "done" ? "bg-pass" : r.state === "current" ? "bg-accent ring-4 ring-accent-soft" : r.state === "returned" ? "bg-warn" : "bg-line-2",
            )}
          />
          <span className="min-w-0">
            <span className="block text-ink">
              {r.title}・{r.approver_name}
            </span>
            <span className="block text-xs text-ink-3">
              {{ done: "承認済み", current: "承認待ち", waiting: "これから", returned: "差し戻し" }[r.state]}
              {r.at && `・${formatDateTime(r.at)}`}
              {r.comment && `・「${r.comment}」`}
            </span>
          </span>
        </li>
      ))}
    </ol>
  );
}

export function ApprovalBar({ sections, onApprove, onReturn, busy, error }: {
  sections: { key: string; title: string }[];
  onApprove: () => void;
  onReturn: (comment: string, section: string | null) => void;
  busy: boolean;
  error: string | null;
}) {
  const [returning, setReturning] = useState(false);
  const [comment, setComment] = useState("");
  const [target, setTarget] = useState<string>("");
  return (
    <section aria-label="決裁" className="rounded-xl bg-panel p-4 shadow-lift ring-1 ring-line">
      {returning ? (
        <div className="space-y-2">
          <label className="block text-sm font-medium text-ink" htmlFor="return-comment">
            差し戻しの理由
          </label>
          <select
            aria-label="指摘する欄"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            className="h-9 w-full rounded-md border border-line-2 bg-panel px-2 text-sm text-ink"
          >
            <option value="">申請書全体</option>
            {sections.map((s) => (
              <option key={s.key} value={s.key}>
                {s.title}
              </option>
            ))}
          </select>
          <textarea
            id="return-comment"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            rows={3}
            placeholder="何を直してほしいかを書く（担当者はこのコメントをそのまま指示にして直せます）"
            className="w-full resize-none rounded-md border border-line-2 bg-panel px-3 py-2 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
          />
          <div className="flex gap-2">
            <Button variant="primary" disabled={busy || !comment.trim()} onClick={() => onReturn(comment.trim(), target || null)}>
              差し戻す
            </Button>
            <Button variant="ghost" onClick={() => setReturning(false)}>
              やめる
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" className="h-11 flex-1 text-base sm:h-9 sm:flex-none sm:text-sm" disabled={busy} onClick={onApprove}>
            {busy ? <LoaderCircle className="size-4 animate-spin" /> : <Check className="size-4" />}
            承認する
          </Button>
          <Button className="h-11 flex-1 text-base sm:h-9 sm:flex-none sm:text-sm" disabled={busy} onClick={() => setReturning(true)}>
            <RotateCcw className="size-4" />
            差し戻す
          </Button>
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-xs text-fail-ink">{error}</p>}
    </section>
  );
}

// ---- 版 ----------------------------------------------------------------------------

/** 原本と照らして人が確認済みにできる指摘（サーバーの ACKNOWLEDGEABLE と同じ）。理由の欠けは書くまで提出できない */
const ACKNOWLEDGEABLE = new Set(["number", "date", "name", "citation"]);

const AUTHOR = { ai: "AI", human: "手で修正", template: "定型文" } as Record<string, string>;

export function VersionsMenu({ app, onRestore, disabled }: { app: App; onRestore: (n: number) => void; disabled: boolean }) {
  if (!app.versions.length) return null;
  const cur = app.current?.number;
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button size="sm" variant="ghost">
          <History className="size-3.5" />
          v{cur}
          <ChevronDown className="size-3" />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align="end" sideOffset={6} className="pop z-50 max-h-80 w-72 overflow-y-auto rounded-xl border border-line bg-panel p-1.5 shadow-pop">
          {[...app.versions].reverse().map((v) => (
            <DropdownMenu.Item
              key={v.number}
              disabled={disabled || v.number === cur}
              onSelect={() => onRestore(v.number)}
              className="flex cursor-pointer items-start gap-2 rounded-lg px-2.5 py-2 text-sm outline-none data-[disabled]:cursor-default data-[highlighted]:bg-sunken"
            >
              <span className="num w-7 shrink-0 font-semibold text-ink">v{v.number}</span>
              <span className="min-w-0 flex-1">
                <span className="block text-ink">
                  {AUTHOR[v.author_kind] ?? v.author_kind}
                  {v.author_name && `・${v.author_name}`}
                  {!v.ok && <VerdictGlyph verdict="warn" size={12} className="ml-1.5 inline" />}
                </span>
                <span className="block truncate text-xs text-ink-3">
                  {v.instruction ? `「${v.instruction}」・` : ""}
                  {formatDateTime(v.created_at)}
                </span>
              </span>
              {v.number !== cur && <span className="shrink-0 text-2xs text-ink-3">この版に戻す</span>}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
