import { Check, PenLine, X } from "lucide-react";
import { type ReactNode, useCallback, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Tip } from "@/components/ui/Tooltip";
import { cx } from "@/lib/cx";
import { formatDateShort, formatNumber } from "@/lib/format";
import { type App, type Body, type Fact, type Issue, sectionText } from "./api";
import { type LiveText, useLiveSection } from "./stream";

const CITE = /\[\[(F\d+)\]\]/g;
const shortName = (n: string) => n.replace(/(株式会社|合同会社|有限会社)/g, "").trim();

export type Section = { key: string; no: string; title: string; hint?: string };

/** 申請書の欄の並び（第 17 条）。二 選定理由 → 三 非選定理由（見積ごと）→ 四 規程が求める理由 */
export function sectionsOf(app: App, body: Body | null): Section[] {
  const chosen = app.selection.quote_id;
  const out: Section[] = [{ key: "selection_reason", no: "二", title: "選定理由" }];
  for (const [q, name] of Object.entries(app.suppliers)) {
    if (q !== chosen) out.push({ key: `non_selection.${q}`, no: "三", title: `非選定理由：${shortName(name)}` });
  }
  for (const r of app.required_reasons) out.push({ key: `special_reasons.${r.code}`, no: "四", title: `${r.article}の理由`, hint: r.label });
  // 本文にあって一覧にない欄（選択を変えた後の古い欄など）も落とさずに見せる
  if (body) {
    for (const k of Object.keys(body.special_reasons ?? {}))
      if (!out.some((s) => s.key === `special_reasons.${k}`)) out.push({ key: `special_reasons.${k}`, no: "四", title: `理由（${k}）` });
  }
  return out;
}

/** 本文を描く：[[F3]] を小さな番号の印に、検証で止まった箇所に琥珀の下線を。
 *  流れている間は、最後の数文字を薄く描き（tail）、番号は現れるときに小さく弾ませる。 */
export function RichText({ text, issues, facts, activeFact, onCite, caret, tail = 0, waiting = false }: {
  text: string;
  issues: Issue[];
  facts: Map<string, Fact>;
  activeFact: string | null;
  onCite: (id: string) => void;
  caret?: boolean;
  tail?: number;
  waiting?: boolean; // 文字は追いついていて、次が届くのを待っている（キャレットを点滅させる）
}) {
  const fresh = tail > 0 ? text.slice(text.length - tail) : "";
  if (fresh) text = text.slice(0, text.length - tail);
  const nodes: ReactNode[] = [];
  let last = 0;
  let n = 0;
  const pushPlain = (s: string) => {
    let rest = s;
    const spans = issues.map((i) => i.span).filter((x): x is string => !!x);
    while (rest) {
      const hit = spans
        .map((sp) => ({ sp, at: rest.indexOf(sp) }))
        .filter((h) => h.at >= 0)
        .sort((a, b) => a.at - b.at)[0];
      if (!hit) {
        nodes.push(rest);
        break;
      }
      if (hit.at > 0) nodes.push(rest.slice(0, hit.at));
      nodes.push(
        <mark key={`m${n++}`} data-issue className="rounded-[2px] bg-warn-soft px-0.5 text-warn-ink underline decoration-warn decoration-wavy underline-offset-4">
          {hit.sp}
        </mark>,
      );
      rest = rest.slice(hit.at + hit.sp.length);
    }
  };
  for (const m of text.matchAll(CITE)) {
    pushPlain(text.slice(last, m.index).replace(/\s+$/, ""));
    const id = m[1]!;
    const f = facts.get(id);
    const end = (m.index ?? 0) + m[0].length;
    // 番号のすぐ後の句読点は、番号と同じ行に置く（「。」だけが次の行に落ちないように）
    const glue = /^[。、．，）」]/.test(text.slice(end)) ? text[end]! : "";
    const cite = (
      <Tip key={`c${n++}`} content={f ? f.text : "事実の一覧にない番号"}>
        <button
          type="button"
          onClick={() => onCite(id)}
          className={cx(
            "cite num mx-px inline-grid h-4 min-w-4 -translate-y-1.5 place-items-center rounded-[4px] px-0.5 align-baseline text-[10px] leading-none font-semibold transition-colors duration-150",
            !f ? "bg-fail-soft text-fail-ink" : activeFact === id ? "bg-accent text-on-accent" : "bg-accent-soft text-accent-ink hover:bg-accent hover:text-on-accent",
          )}
          aria-label={`根拠 ${id}`}
        >
          {id.slice(1)}
        </button>
      </Tip>
    );
    nodes.push(
      glue ? (
        <span key={`g${n++}`} className="whitespace-nowrap">
          {cite}
          {glue}
        </span>
      ) : (
        cite
      ),
    );
    last = end + glue.length;
  }
  pushPlain(text.slice(last));
  return (
    <>
      {nodes}
      {[...fresh].map((ch, i) => (
        // 新しい文字ほど薄い。1 コマごとに先頭へ送られ、濃くなっていく
        <span key={`t${text.length + i}`} style={{ opacity: 1 - 0.82 * ((i + 1) / (fresh.length + 1)) ** 1.6 }}>
          {ch}
        </span>
      ))}
      {caret && <span aria-hidden data-caret className={cx("caret ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 rounded-full bg-accent", waiting && "caret-wait")} />}
    </>
  );
}

/** 一 選定の内容：コードが事実から描く（AI は書かない）。 */
export function SelectionSummary({ app }: { app: App }) {
  const s = app.selection;
  return (
    <section className="@container rounded-lg bg-panel-2 px-4 py-3.5">
      <div className="text-xs font-medium text-ink-3">一　選定の内容</div>
      {/* 並べる数は画面ではなくパネルの幅で決める（右の細いパネルでも社名・金額が切れないように） */}
      <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-2 @lg:grid-cols-4">
        <div className="col-span-2 min-w-0">
          <dt className="text-xs text-ink-3">取引先</dt>
          <dd className="text-sm font-semibold text-ink">
            {s.supplier_name ?? "—"}
            {!s.recommended && <span className="ml-1.5 text-xs font-normal text-accent-ink">推薦と異なる選択</span>}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-ink-3">総調達コスト</dt>
          <dd className="num text-sm font-semibold text-ink">{s.total != null ? `${formatNumber(s.total)}円` : "—"}</dd>
        </div>
        <div>
          <dt className="text-xs text-ink-3">着荷予定</dt>
          <dd className="num text-sm font-semibold text-ink">{s.arrival ? formatDateShort(s.arrival) : "—"}</dd>
        </div>
      </dl>
      {s.breakdown.length > 1 && (
        <p className="num mt-1.5 text-xs text-ink-3">
          内訳：{s.breakdown.filter((b) => b.amount).map((b) => `${b.label} ${formatNumber(b.amount as number)}円`).join("・")}
        </p>
      )}
      <p className="mt-1.5 text-xs text-ink-3">
        決裁：{app.route.map((r) => `${r.title}（${r.approver_name}）`).join(" → ") || "—"}
        {s.decision_amount != null && `・基準額 ${formatNumber(s.decision_amount)}円`}
      </p>
    </section>
  );
}

/** 1 つの欄。読む・流れてくる・差分を採否する・直接直す、のどれかで描く。 */
export function SectionBlock({ section, text: settled, previous, issues, facts, activeFact, onCite, writing, editable, onSave, onAccept, onReject, decided, live = null, streaming = false }: {
  section: Section;
  text: string;
  previous?: string; // 差分の元（AI の案を見せているとき）
  issues: Issue[];
  facts: Map<string, Fact>;
  activeFact: string | null;
  onCite: (id: string) => void;
  writing?: boolean;
  editable?: boolean;
  onSave?: (text: string) => Promise<void>;
  onAccept?: () => void;
  onReject?: () => void;
  decided?: "accepted" | "rejected";
  live?: LiveText | null; // エージェントが書いている間の文章
  streaming?: boolean;
}) {
  // エージェントが書いている間は、流れの表示（1 コマずつ・欄の順に）。それ以外は保存された本文
  const flowing = useLiveSection(streaming ? live : null, section.key);
  const text = flowing ? flowing.text : settled;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(text);
  const [saving, setSaving] = useState(false);
  const focus = useCallback((el: HTMLTextAreaElement | null) => {
    if (el) {
      el.focus();
      el.style.height = `${el.scrollHeight}px`;
    }
  }, []);
  const changed = previous !== undefined && previous !== text;

  return (
    <section data-section={section.key} className="group relative scroll-mt-24">
      <header className="flex items-baseline gap-2">
        <h3 className="text-sm font-semibold text-ink">
          <span className="mr-1.5 text-ink-3">{section.no}</span>
          {section.title}
        </h3>
        {section.hint && <span className="text-xs text-ink-3">{section.hint}</span>}
        {editable && !editing && !changed && (
          <button
            type="button"
            onClick={() => {
              setDraft(text);
              setEditing(true);
            }}
            aria-label={`${section.title}を直接直す`}
            className="press ml-auto grid size-7 place-items-center rounded-md text-ink-3 transition-[opacity,background-color,color] duration-150 group-hover:opacity-100 hover:bg-sunken hover:text-ink focus-visible:opacity-100 [@media(hover:hover)]:opacity-0"
          >
            <PenLine className="size-3.5" />
          </button>
        )}
      </header>

      {editing ? (
        <div className="mt-1.5">
          <textarea
            ref={focus}
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value);
              e.target.style.height = "auto";
              e.target.style.height = `${e.target.scrollHeight}px`;
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") setEditing(false);
            }}
            className="w-full resize-none rounded-md border border-line-2 bg-panel px-3 py-2 text-[15px] leading-7 text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
          />
          <div className="mt-1.5 flex items-center gap-2">
            <Button
              size="sm"
              variant="primary"
              disabled={saving}
              onClick={async () => {
                setSaving(true);
                try {
                  await onSave?.(draft);
                  setEditing(false);
                } finally {
                  setSaving(false);
                }
              }}
            >
              保存する
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              やめる
            </Button>
            <span className="text-xs text-ink-3">根拠の番号は [[F3]] の形で書きます</span>
          </div>
        </div>
      ) : changed && !decided ? (
        <div className="mt-1.5 rounded-lg ring-1 ring-accent-line">
          <p className="px-3.5 pt-2.5 text-[15px] leading-7 text-ink-3 line-through decoration-ink-3/60">
            <RichText text={previous} issues={[]} facts={facts} activeFact={null} onCite={onCite} />
          </p>
          <p className="bg-accent-soft/60 px-3.5 py-2.5 text-[15px] leading-7 text-ink">
            <RichText text={text} issues={issues} facts={facts} activeFact={activeFact} onCite={onCite} />
          </p>
          <div className="flex items-center gap-2 border-t border-accent-line px-3.5 py-2">
            <Button size="sm" variant="primary" onClick={onAccept}>
              <Check className="size-3.5" />
              採用
            </Button>
            <Button size="sm" variant="ghost" onClick={onReject}>
              <X className="size-3.5" />
              やめる
            </Button>
          </div>
        </div>
      ) : (
        <p
          data-streaming={flowing ? true : undefined}
          className={cx(
            "mt-1 text-[15px] leading-7 text-ink",
            !text && !writing && "text-ink-3",
            decided === "rejected" && changed && "text-ink",
          )}
        >
          {text || writing ? (
            <RichText
              text={decided === "rejected" && previous !== undefined ? previous : text}
              issues={flowing ? [] : issues}
              facts={facts}
              activeFact={activeFact}
              onCite={onCite}
              tail={flowing?.tail ?? 0}
              caret={flowing?.caret ?? false}
              waiting={flowing?.waiting ?? false}
            />
          ) : (
            "まだ書かれていません"
          )}
        </p>
      )}
    </section>
  );
}

export function bodyText(body: Body | null, key: string): string {
  return body ? sectionText(body, key) : "";
}
