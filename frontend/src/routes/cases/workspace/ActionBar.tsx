import { Check, CircleStop, LoaderCircle, Lock, RefreshCw, Send, Sparkles, Undo2 } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/lib/cx";
import { ApprovalBar } from "../application/Panels";
import type { Session } from "../application/useApplicationSession";
import type { Evaluation } from "../compare/model";

export type Stage = 1 | 2 | 3;
const STAGES: { n: Stage; label: string }[] = [
  { n: 1, label: "比較・選定" },
  { n: 2, label: "申請書" },
  { n: 3, label: "決裁" },
];

/** 案件の段階：比較・選定 → 申請書 → 決裁 */
export function stageOf(caseStatus: string, appStatus: string | undefined): Stage {
  if (caseStatus === "pending_approval" || caseStatus === "approved" || appStatus === "pending" || appStatus === "approved") return 3;
  if (caseStatus === "drafting" || caseStatus === "returned" || (appStatus && appStatus !== "none")) return 2;
  return 1;
}

export function Stepper({ stage, className }: { stage: Stage; className?: string }) {
  return (
    <ol aria-label="段階" className={cx("flex items-center gap-1.5 text-xs", className)}>
      {STAGES.map((s, i) => (
        <li key={s.n} className="flex items-center gap-1.5">
          {i > 0 && <span aria-hidden className={cx("h-px w-5 sm:w-8", s.n <= stage ? "bg-accent" : "bg-line-2")} />}
          <span
            aria-current={s.n === stage ? "step" : undefined}
            className={cx(
              "inline-flex h-6 items-center gap-1.5 rounded-full pr-2.5 pl-1 font-medium whitespace-nowrap",
              s.n === stage ? "bg-accent-soft text-accent-ink" : s.n < stage ? "text-ink-2" : "text-ink-3",
            )}
          >
            <span
              className={cx(
                "grid size-4 place-items-center rounded-full text-2xs",
                s.n < stage ? "bg-accent text-on-accent" : s.n === stage ? "bg-accent text-on-accent" : "bg-sunken text-ink-3",
              )}
            >
              {s.n < stage ? <Check className="size-2.5" strokeWidth={3} /> : s.n}
            </span>
            {s.label}
          </span>
        </li>
      ))}
    </ol>
  );
}

type Action = { label: string; icon?: ReactNode; onClick?: () => void; disabled?: boolean; busy?: boolean; keys?: string };
type Guide = { tone: "neutral" | "accent" | "warn" | "pass"; text: ReactNode; primary?: Action; secondary?: Action[] };

const shortName = (n: string) => n.replace(/(株式会社|合同会社|有限会社)/g, "").trim();

/** いまの状態から、次にやることを 1 文と 1 つの主な操作に。 */
function guide(ev: Evaluation | undefined, s: Session, isBuyer: boolean): Guide | null {
  const app = s.app;
  if (!ev || !app) return null;
  const r = ev.recommendation;
  if (r.out_of_scope) return { tone: "warn", text: "この購買は規程の対象外です。設備投資の手続きへ案内し、案件を取り下げます" };
  if (!ev.quotes.length) return { tone: "neutral", text: "見積の到着を待っています。届いたら「見積の原本」に入れてください" };
  if (!app.selection.quote_id) {
    return {
      tone: "neutral",
      text: "足りない情報がそろうと推薦できます。仕入先に照会してください",
      primary: isBuyer ? { label: "仕入先に照会する", icon: <Lock className="size-3.5" />, disabled: true } : undefined,
    };
  }
  const route = app.route.map((x) => x.title).join(" → ");
  const who = app.route.find((x) => x.state === "current");

  if (app.status === "approved") return { tone: "pass", text: `承認されました。${route}の決裁が済んでいます` };
  if (app.status === "pending") {
    if (app.can_approve) return null; // 決裁者の操作は ApprovalBar
    return {
      tone: "neutral",
      text: `${who ? `${who.title}（${who.approver_name}）` : "決裁者"}の承認待ちです`,
      secondary: app.can_edit ? [{ label: "取り下げて直す", icon: <Undo2 className="size-3.5" />, onClick: () => s.actions.withdraw.mutate() }] : undefined,
    };
  }
  if (!app.can_edit) return { tone: "neutral", text: app.current ? "購買担当が申請書を作っています" : "購買担当が発注先を選んで申請書を作ります" };

  if (s.running) return { tone: "accent", text: "エージェントが書いています。Esc で止められます", primary: { label: "止める", icon: <CircleStop className="size-3.5" />, onClick: s.stop, keys: "Escape" } };
  const name = shortName(app.selection.supplier_name ?? "");
  if (!app.current) {
    const text = app.selection.recommended
      ? <>発注先を選んでください。推薦は<b className="font-semibold">{name}</b>です。よければ下書きを作ります</>
      : <><b className="font-semibold">{name}</b>を選んでいます（推薦と異なる）。よければ下書きを作ります</>;
    return { tone: "accent", text, primary: { label: `${name}で下書きを作る`, icon: <Sparkles className="size-3.5" />, onClick: () => void s.run("draft", s.instruction.trim()) } };
  }
  if (s.proposal && s.changed.length) {
    return { tone: "accent", text: `直した案を確かめてください（あと ${s.pending.length} か所）。欄ごとに採用・やめるを選べます`, primary: { label: "すべて採用", icon: <Check className="size-3.5" />, onClick: () => void s.acceptAll() } };
  }
  if (app.current.stale) {
    return { tone: "warn", text: "書いた後に、見積や発注先の選択が変わりました", primary: { label: "いまの事実で書き直す", icon: <RefreshCw className="size-3.5" />, onClick: () => void s.run("draft", "") } };
  }
  const submitLabel = app.status === "returned" ? "直して再提出する" : `${route}に提出する`;
  const submit: Action = {
    label: submitLabel,
    icon: <Send className="size-3.5" />,
    busy: s.actions.submit.isPending,
    onClick: () => s.actions.submit.mutate(undefined, { onError: (e) => s.setError(e.message) }),
  };
  if (s.blocks.length) {
    const reasons = s.blocks.filter((i) => i.kind === "reason").length;
    return {
      tone: "warn",
      text: reasons === s.blocks.length ? `あと ${reasons} か所、理由を書くと提出できます` : `提出の前に ${s.blocks.length} か所を確かめてください`,
      primary: { ...submit, disabled: true },
    };
  }
  return {
    tone: "pass",
    text: app.status === "returned" ? "差し戻しのコメントを反映したら、再提出できます" : `数字と社名はすべて事実と一致しています。提出すると${route}の承認に回ります`,
    primary: submit,
  };
}

const TONE = { neutral: "bg-line-2", accent: "bg-accent", warn: "bg-warn", pass: "bg-pass" } as const;

/** 画面の下に常駐する操作バー：いまやることを 1 文で、主な操作を右に。 */
export function ActionBar({ ev, s, isBuyer, extra }: { ev: Evaluation | undefined; s: Session; isBuyer: boolean; extra?: ReactNode }) {
  const app = s.app;
  if (app?.can_approve && app.status === "pending") {
    return (
      <div className="action-bar">
        <ApprovalBar
          sections={s.sections.map((x) => ({ key: x.key, title: `${x.no} ${x.title}` }))}
          busy={s.actions.approve.isPending || s.actions.giveBack.isPending}
          error={(s.actions.approve.error ?? s.actions.giveBack.error)?.message ?? null}
          onApprove={() => s.actions.approve.mutate(null)}
          onReturn={(comment, section) => s.actions.giveBack.mutate({ comment, targets: section ? [{ section }] : [] })}
        />
      </div>
    );
  }
  const g = guide(ev, s, isBuyer);
  if (!g) return null;
  return (
    <div role="region" aria-label="いまやること" className="action-bar flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-panel px-4 py-3 shadow-lift ring-1 ring-line">
      <span aria-hidden className={cx("size-2 shrink-0 self-start rounded-full mt-1.5 sm:self-center sm:mt-0", TONE[g.tone])} />
      <p aria-live="polite" className="min-w-0 flex-1 basis-60 text-sm text-ink">
        {g.text}
      </p>
      {extra}
      {g.secondary?.map((a) => (
        <Button key={a.label} variant="ghost" size="sm" onClick={a.onClick} disabled={a.disabled}>
          {a.icon}
          {a.label}
        </Button>
      ))}
      {g.primary && (
        <Button variant="primary" onClick={g.primary.onClick} disabled={g.primary.disabled || g.primary.busy} aria-keyshortcuts={g.primary.keys} className="w-full sm:w-auto">
          {g.primary.busy ? <LoaderCircle className="size-3.5 animate-spin" /> : g.primary.icon}
          {g.primary.label}
        </Button>
      )}
    </div>
  );
}

