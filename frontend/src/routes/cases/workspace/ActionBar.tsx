import { Check, CircleStop, Inbox, LoaderCircle, MailPlus, RefreshCw, Send, Sparkles, Undo2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/lib/cx";
import { ApprovalBar } from "../application/Panels";
import { RETURN_PREFIX, type Session } from "../application/useApplicationSession";
import type { Evaluation } from "../compare/model";
import type { InquirySession } from "../mail/useInquiry";
import type { Rfq } from "../mail/useRfq";
import { formatDateShort } from "@/lib/format";
import { useToday } from "@/lib/today";

export type Stage = 1 | 2 | 3 | 4;
const STAGES: { n: Stage; label: string }[] = [
  { n: 1, label: "見積依頼" },
  { n: 2, label: "比較・選定" },
  { n: 3, label: "申請書" },
  { n: 4, label: "決裁" },
];

/** 案件の段階：見積依頼 → 比較・選定 → 申請書 → 決裁 */
export function stageOf(caseStatus: string, appStatus: string | undefined): Stage {
  if (caseStatus === "pending_approval" || caseStatus === "approved" || appStatus === "pending" || appStatus === "approved") return 4;
  if (caseStatus === "drafting" || caseStatus === "returned" || (appStatus && appStatus !== "none")) return 3;
  if (caseStatus === "received" || caseStatus === "collecting") return 1;
  return 2;
}

export function Stepper({ stage, className }: { stage: Stage; className?: string }) {
  // 開いたときに済んでいた段はそのまま。見ている間に済んだ段だけ、チェックを現す
  const [opened] = useState(stage);
  return (
    <ol aria-label="段階" className={cx("flex items-center gap-1.5 text-xs", className)}>
      {STAGES.map((s, i) => (
        <li key={s.n} className="flex items-center gap-1.5">
          {/* 段階が進むと、つなぎの線が左から満ちる */}
          {i > 0 && (
            <span aria-hidden className="relative h-px w-3 overflow-hidden bg-line-2 sm:w-6">
              <span
                className="absolute inset-0 origin-left bg-accent transition-transform duration-500 ease-[var(--ease-out)]"
                style={{ transform: s.n <= stage ? "scaleX(1)" : "scaleX(0)" }}
              />
            </span>
          )}
          <span
            aria-current={s.n === stage ? "step" : undefined}
            className={cx(
              "inline-flex h-6 items-center gap-1.5 rounded-full pr-2.5 pl-1 font-medium whitespace-nowrap transition-[background-color,color] delay-150 duration-300",
              s.n === stage ? "bg-accent-soft text-accent-ink" : s.n < stage ? "text-ink-2" : "text-ink-3",
            )}
          >
            <span
              className={cx(
                "grid size-4 place-items-center rounded-full text-2xs transition-colors delay-150 duration-300",
                s.n <= stage ? "bg-accent text-on-accent" : "bg-sunken text-ink-3",
              )}
            >
              {s.n < stage ? <Check key="done" className={cx("size-2.5", s.n >= opened && "check-in")} strokeWidth={3} /> : <span key="n">{s.n}</span>}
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

/** 見積依頼の段階（受付・見積回収中）：依頼先を選ぶ → 依頼メールを確かめる → 送る → 回答を待つ。 */
function rfqGuide(r: Rfq, today: string, close?: () => void): Guide | null {
  const st = r.state;
  if (!st) return null;
  // 比較・選定に進んだ後の追加の依頼：選ぶ → 確かめる → 送る。送ったら閉じて比較に戻る
  if (close && !r.drafts) {
    const k = r.selection.length;
    return {
      tone: "accent",
      text: k ? `${k} 社に追加で依頼します。依頼メールの下書きを作ります` : "追加で見積を依頼する仕入先を選んでください",
      primary: { label: "依頼メールを確かめる", icon: <MailPlus className="size-3.5" />, onClick: () => void r.review(), busy: r.reviewing, disabled: !k },
      secondary: [{ label: "やめる", onClick: close }],
    };
  }
  const sent = st.requests.length;
  const open = st.requests.filter((x) => !x.answered_at && !x.declined);
  if (!st.can_send) {
    return sent
      ? { tone: "neutral", text: `仕入先の回答を待っています（${sent - open.length}/${sent} 社）` }
      : { tone: "neutral", text: "購買担当が見積を依頼する仕入先を選んでいます" };
  }
  const n = r.drafts?.length ?? 0;
  if (r.drafts) {
    const short = !close && sent + n < st.needed;
    return {
      tone: short ? "warn" : "accent",
      text: short ? (
        <>
          {n} 社に依頼します。規程では {st.needed} 社以上の見積が要るため、このままだと申請書に<b className="font-semibold">特命理由</b>が要ります
        </>
      ) : (
        `${n} 社に依頼メールを送ります。右で本文を確かめて、必要なら直してください`
      ),
      primary: {
        label: `${n} 社に送る`,
        icon: <Send className="size-3.5" />,
        onClick: () => r.send.mutate(undefined, { onSuccess: () => close?.() }),
        busy: r.send.isPending || r.reviewing,
        disabled: !n,
      },
      secondary: [{ label: close ? "選び直す" : "やめる", onClick: () => r.setDrafts(null) }],
    };
  }
  if (r.selection.length || !sent) {
    const k = r.selection.length;
    return {
      tone: "accent",
      text: sent
        ? `追加で ${k} 社に依頼します`
        : k
          ? `${k} 社を選んでいます（規程では ${st.needed} 社以上）。依頼メールの下書きを作ります`
          : `見積を依頼する仕入先を選んでください（${st.needed} 社以上）`,
      primary: { label: "依頼メールを確かめる", icon: <MailPlus className="size-3.5" />, onClick: () => void r.review(), busy: r.reviewing, disabled: !k },
    };
  }
  const due = open.length ? open.map((x) => x.due_on).sort()[0] : null;
  const late = open.filter((x) => x.due_on < today);
  if (late.length) {
    return {
      tone: "warn",
      text: (
        <>
          回答期限の <span className="num">{formatDateShort(late[0]!.due_on)}</span> を過ぎても、{late.map((x) => shortName(x.supplier_name)).join("・")}から見積が届いていません。
          催促すると、新しい期限 <span className="num">{formatDateShort(st.due_on)}</span> でもう一度お願いします
        </>
      ),
      primary: { label: "催促メールを送る", icon: <Send className="size-3.5" />, onClick: () => r.remind.mutate(), busy: r.remind.isPending },
      secondary: [{ label: "今すぐ受信", icon: <Inbox className="size-3.5" />, onClick: () => r.fetchNow.mutate() }],
    };
  }
  return {
    tone: "neutral",
    text: (
      <>
        回答 <b className="num font-semibold">{sent - open.length}/{sent}</b> 社{due && <span className="num">・期限 {formatDateShort(due)}</span>}。届いた見積は自動で読み取ります
      </>
    ),
    primary: { label: "今すぐ受信", icon: <Inbox className="size-3.5" />, onClick: () => r.fetchNow.mutate(), busy: r.fetchNow.isPending },
  };
}

/** いまの状態から、次にやることを 1 文と 1 つの主な操作に。 */
export type Review = { count: number; reading: number; open: () => void } | null;

/** 推薦が保留のとき：足りない項目を照会する → 回答を待つ。 */
function inquiryGuide(inq: InquirySession, fetchNow: Rfq["fetchNow"] | undefined, isBuyer: boolean): Guide | null {
  const st = inq.state;
  if (!st) return null;
  if (inq.drafts) {
    const n = inq.drafts.length;
    return {
      tone: "accent",
      text: `${n} 社に照会します。右で本文を確かめて、必要なら直してください`,
      primary: { label: `${n} 社に照会を送る`, icon: <Send className="size-3.5" />, onClick: () => inq.send.mutate(), busy: inq.send.isPending, disabled: !n },
      secondary: [{ label: "やめる", onClick: () => inq.setDrafts(null) }],
    };
  }
  const sent = st.inquiries.filter((i) => i.status === "sent");
  if (sent.length) {
    const total = st.inquiries.filter((i) => i.status !== "undone").length;
    return {
      tone: "neutral",
      text: (
        <>
          照会の回答を待っています（<b className="num font-semibold">{total - sent.length}/{total}</b> 社）。回答は自動で読み取って補い、推薦を出し直します
        </>
      ),
      primary: fetchNow && isBuyer ? { label: "今すぐ受信", icon: <Inbox className="size-3.5" />, onClick: () => fetchNow.mutate(), busy: fetchNow.isPending } : undefined,
    };
  }
  if (st.needs.length && st.can_send) {
    const what = st.needs.map((n) => `${shortName(n.supplier_name)}：${n.labels.join("・")}`).join("、");
    return {
      tone: "accent",
      text: `足りない項目を ${st.needs.length} 社に照会します（${what}）`,
      primary: { label: "照会メールを確かめる", icon: <MailPlus className="size-3.5" />, onClick: inq.review, busy: inq.reviewing },
    };
  }
  return null;
}

function guide(ev: Evaluation | undefined, s: Session, isBuyer: boolean, review: Review, inq?: InquirySession | null, fetchNow?: Rfq["fetchNow"]): Guide | null {
  const app = s.app;
  if (!ev || !app) return null;
  const r = ev.recommendation;
  if (r.out_of_scope) return { tone: "warn", text: "この購買は規程の対象外です。設備投資の手続きへ案内し、案件を取り下げます" };
  const route = app.route.map((x) => x.title).join(" → ");
  const who = app.route.find((x) => x.state === "current");
  // 提出した後は、見積や推薦の状態に関係なく決裁の状況だけを示す
  if (app.status === "approved") return { tone: "pass", text: `承認されました。${route}の決裁が済んでいます` };
  if (app.status === "pending") {
    if (app.can_approve) return null; // 決裁者の操作は ApprovalBar
    return {
      tone: "neutral",
      text: `${who ? `${who.title}（${who.approver_name}）` : "決裁者"}の承認待ちです`,
      secondary: app.can_edit ? [{ label: "取り下げて直す", icon: <Undo2 className="size-3.5" />, onClick: () => s.actions.withdraw.mutate() }] : undefined,
    };
  }
  // 申請書を書く前は、届いた見積をすべて比較に入れてから進める（推薦が変わりうるため）
  if (review && !app.current && (review.count || review.reading)) {
    const more = review.reading ? `（ほかに読み取り中 ${review.reading} 件）` : "";
    if (review.count) {
      return {
        tone: "accent",
        text: ev.quotes.length
          ? `届いた見積があと ${review.count} 件、確認を待っています${more}。すべて比較に入れると、推薦が変わることがあります`
          : `届いた見積が ${review.count} 件、確認を待っています${more}。読み取った値を原本と見比べて確定すると、比較に入ります`,
        primary: isBuyer ? { label: "見積を確かめる", icon: <Check className="size-3.5" />, onClick: review.open } : undefined,
      };
    }
    return { tone: "neutral", text: `届いた見積を読み取っています（${review.reading} 件）。読み終わると、ここで確かめられます` };
  }
  if (!ev.quotes.length) return { tone: "neutral", text: "見積の到着を待っています。届いたら「見積の原本」に入れてください" };
  // 照会の下書き中・回答待ちのあいだは、推薦が出ていても照会の状況を示す（回答で推薦が変わりうる）
  if (inq && (inq.drafts || !app.selection.quote_id || inq.state?.inquiries.some((i) => i.status === "sent"))) {
    const g = inquiryGuide(inq, fetchNow, isBuyer);
    if (g) return g;
  }
  if (!app.selection.quote_id) {
    return {
      tone: "neutral",
      text: "足りない情報がそろうと推薦できます。仕入先に照会してください",
    };
  }
  if (!app.can_edit) {
    if (app.is_owner) return { tone: "neutral", text: "照会の回答がそろうと、下書きを作れます" };
    if (app.status === "returned") return { tone: "neutral", text: "差し戻しを受けて、購買担当が申請書を直しています" };
    return { tone: "neutral", text: app.current ? "購買担当が申請書を作っています" : "購買担当が発注先を選んで申請書を作ります" };
  }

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
  const ret = app.last_return;
  if (app.status === "returned" && ret && new Date(app.current.created_at) < new Date(ret.at)) {
    return {
      tone: "warn",
      text: `${ret.by}さんの差し戻しコメントを反映した案を作ります。欄ごとに採用を選べます`,
      primary: { label: "コメントを反映して直す", icon: <Sparkles className="size-3.5" />, onClick: () => void s.run("revise", `${RETURN_PREFIX}${ret.comment}`, null) },
    };
  }
  const submitLabel = app.status === "returned" ? "再提出する" : `${route}に提出する`;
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
    text: app.status === "returned" ? `直した申請書は、数字と社名がすべて事実と一致しています。再提出すると${route}の承認に回ります` : `数字と社名はすべて事実と一致しています。提出すると${route}の承認に回ります`,
    primary: submit,
  };
}

const TONE = { neutral: "bg-line-2", accent: "bg-accent", warn: "bg-warn", pass: "bg-pass" } as const;

/** 画面の下に常駐する操作バー：いまやることを 1 文で、主な操作を右に。 */
export function ActionBar({ ev, s, isBuyer, rfq, adding, inq, fetchNow, review = null, extra }: { ev: Evaluation | undefined; s: Session; isBuyer: boolean; rfq?: Rfq | null; adding?: () => void; inq?: InquirySession | null; fetchNow?: Rfq["fetchNow"]; review?: Review; extra?: ReactNode }) {
  const app = s.app;
  const today = useToday();
  if (app?.can_approve && app.status === "pending") {
    return (
      <div className="action-bar">
        <ApprovalBar
          sections={s.sections.map((x) => ({ key: x.key, title: x.title }))}
          busy={s.actions.approve.isPending || s.actions.giveBack.isPending}
          error={(s.actions.approve.error ?? s.actions.giveBack.error)?.message ?? null}
          onApprove={() => s.actions.approve.mutate(null)}
          onReturn={(comment, section) => s.actions.giveBack.mutate({ comment, targets: section ? [{ section }] : [] })}
        />
      </div>
    );
  }
  const g = rfq ? rfqGuide(rfq, today, adding) : guide(ev, s, isBuyer, review, inq, fetchNow);
  if (!g) return null;
  // 次にやることが替わったら、文と主な操作が入れ替わったと分かるように入れ直す
  const textKey = typeof g.text === "string" ? g.text : `${g.tone}|${g.primary?.label ?? ""}`;
  return (
    <div role="region" aria-label="いまやること" className="action-bar flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-panel px-4 py-3 shadow-lift ring-1 ring-line">
      <span aria-hidden className={cx("size-2 shrink-0 self-start rounded-full mt-1.5 transition-colors duration-300 sm:self-center sm:mt-0", TONE[g.tone])} />
      <p key={textKey} aria-live="polite" className="bar-in min-w-0 flex-1 basis-60 text-sm text-ink">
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
        <Button key={g.primary.label} variant="primary" onClick={g.primary.onClick} disabled={g.primary.disabled || g.primary.busy} aria-keyshortcuts={g.primary.keys} className="bar-in w-full sm:w-auto">
          {g.primary.busy ? <LoaderCircle className="size-3.5 animate-spin" /> : g.primary.icon}
          {g.primary.label}
        </Button>
      )}
    </div>
  );
}

