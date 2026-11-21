import { useQuery, useQueryClient } from "@tanstack/react-query";
import { startTransition, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { q } from "@/lib/queries";
import { type Body, type Issue, lockCase, sectionText, streamAgent, useApplicationActions, withSection } from "./api";
import { type Section, sectionsOf } from "./DocumentView";
import type { Step } from "./Panels";
import { LiveText } from "./stream";

export type Proposal = { body: Body; base: number; instruction: string };
export type Scope = { section: string; text: string; label: string };

export const RETURN_PREFIX = "決裁者の差し戻しコメントを反映して直す：";

/** 案の見出し。差し戻しからの修正は長いコメントを繰り返さない。 */
export function proposalLabel(instruction: string): string {
  return instruction.startsWith(RETURN_PREFIX) ? "差し戻しコメントを反映した案" : `「${instruction}」で直した案`;
}

/** 申請書の作業の状態（起草・修正の流れ、案の採否、占有）。ワークスペースの右のパネルと、広げた画面で共有する。 */
export function useApplicationSession(caseNo: string) {
  const appQ = useQuery(q.application(caseNo));
  const qc = useQueryClient();
  const actions = useApplicationActions(caseNo);

  const [steps, setSteps] = useState<Step[]>([]);
  // 流れてくる文章は欄ごとに購読する（届くたびに案件の画面全体を描き直さない）
  const [live] = useState(() => new LiveText());
  const [streaming, setStreaming] = useState(false);
  const [writing, setWriting] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [decisions, setDecisions] = useState<Record<string, "accepted" | "rejected">>({});
  const [instruction, setInstruction] = useState("");
  const [scope, setScope] = useState<Scope | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [presetsSaved, setPresets] = useState<string[] | null>(null);
  const abort = useRef<AbortController | null>(null);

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

  const run = async (kind: "draft" | "revise", text: string, sc: Scope | null = scope) => {
    const ctrl = new AbortController();
    abort.current = ctrl;
    live.reset();
    // 遷移として切り替える：補足の画面の「発注先」の要約が、申請書の「一 選定の内容」へ形を変えてつながる
    startTransition(() => {
      setRunning(true);
      setSteps([]);
      setError(null);
      setProposal(null);
      setStreaming(true);
    });
    const upsert = (s: Step) => setSteps((prev) => (prev.some((p) => p.id === s.id) ? prev.map((p) => (p.id === s.id ? s : p)) : [...prev, s]));
    try {
      await streamAgent(
        `/api/cases/${caseNo}/application/${kind}`,
        kind === "draft" ? { instruction: text || null } : { instruction: text, scope: sc ? { section: sc.section, text: sc.text } : null },
        (e) => {
          if (e.type === "step") upsert({ id: e.id, status: e.status, label: e.label });
          else if (e.type === "delta") {
            setWriting(e.section);
            live.append(e.section, e.text);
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
      // 届いた文章を見せ終わるまで待つ（表示は届くより少し遅れて、なめらかに進むため）
      await live.drain();
    } catch (e) {
      if (ctrl.signal.aborted) upsert({ id: "stopped", status: "done", label: "止めました。書きかけの文章は保存していません" });
      else setError(e instanceof Error ? e.message : "失敗しました");
    } finally {
      // 保存された版が届いてから流れの表示をやめる（いったん古い本文に戻って見えないように）
      await qc.invalidateQueries({ queryKey: ["case", caseNo] });
      setRunning(false);
      setWriting(null);
      setStreaming(false);
      live.reset();
    }
  };

  const sections: Section[] = useMemo(() => (app ? sectionsOf(app, app.current?.body ?? null) : []), [app]);
  const facts = useMemo(() => new Map((app?.facts ?? []).map((f) => [f.id, f])), [app?.facts]);

  // 書かない人（決裁者・依頼者など）。担当の購買担当は、照会中などで今は直せなくても書く人として見せる
  const viewer = !app?.can_edit && !app?.is_owner;
  const shown: Body | null = !app ? null : viewer ? (app.submitted?.body ?? app.current?.body ?? null) : (app.current?.body ?? null);
  const version = !app ? null : viewer ? (app.submitted ?? app.current) : app.current;
  const blocks = (version?.open_blocks ?? []) as Issue[];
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
  const acceptAll = () => commitProposal(Object.fromEntries(changed.map((k) => [k, "accepted"])));
  const decide = (k: string, d: "accepted" | "rejected") => {
    const next = { ...decisions, [k]: d };
    setDecisions(next);
    if (changed.every((c) => next[c])) void commitProposal(next);
  };

  const saveSection = async (key: string, text: string) => {
    if (!shown || !app?.current) return;
    await actions.saveVersion.mutateAsync({ body: withSection(shown, key, text), author_kind: "human", base_number: app.current.number });
  };

  return {
    caseNo, query: appQ, app, actions, canEdit, viewer, presets, setPresets,
    steps, live, streaming, writing, running, proposal, setProposal, decisions, changed, pending,
    instruction, setInstruction, scope, setScope, error, setError,
    sections, facts, shown, version, blocks,
    run, stop, commitProposal, acceptAll, decide, saveSection,
  };
}

export type Session = ReturnType<typeof useApplicationSession>;
