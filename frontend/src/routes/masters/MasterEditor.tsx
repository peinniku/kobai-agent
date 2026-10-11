import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowRight, CheckCircle2, ChevronLeft, LoaderCircle, TriangleAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import { api, type Schemas, unwrap } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { cx } from "@/lib/cx";
import { formatDateTime } from "@/lib/format";

type Kind = "supplier" | "product" | "budget";
type Preview = Schemas["MasterPreviewOut"];

/**
 * マスタの編集の流れ（docs/m6_operations.md §7）：
 * ① 直す → ② 何が変わり、進行中のどの案件の判定が変わるかを見て、理由を書く → ③ 保存（変わった案件へ行ける）。
 * どの段でも、いま何をしていて次に何を押せばよいかを 1 行で示す。
 */
export function MasterEditor({
  kind,
  itemKey,
  changes,
  children,
  onCancel,
  onSaved,
}: {
  kind: Kind;
  itemKey: string;
  changes: Record<string, unknown>;
  children: ReactNode;
  onCancel: () => void;
  onSaved?: (p: Preview) => void;
}) {
  const qc = useQueryClient();
  const [step, setStep] = useState<"edit" | "confirm">("edit");
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const empty = Object.keys(changes).length === 0;

  const check = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/admin/masters/preview", { body: { kind, key: itemKey, changes, reason: "" } })),
    onSuccess: (p) => {
      setPreview(p);
      setStep("confirm");
    },
  });
  const save = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/admin/masters/apply", { body: { kind, key: itemKey, changes, reason } })),
    onSuccess: (p) => {
      void qc.invalidateQueries();
      onSaved?.(p);
    },
  });

  if (step === "confirm" && preview) {
    const nothing = preview.diffs.length === 0;
    return (
      <div className="appear space-y-4">
        <button type="button" onClick={() => setStep("edit")} className="inline-flex items-center gap-1 text-xs text-ink-2 hover:text-ink">
          <ChevronLeft className="size-3.5" aria-hidden />
          戻って直す
        </button>
        {nothing ? (
          <p className="text-sm text-ink-2">いまの値と同じです。変える項目がありません。</p>
        ) : (
          <>
            <section>
              <h3 className="text-xs font-medium text-ink-3">変わること</h3>
              <ul className="mt-1.5 space-y-1">
                {preview.diffs.map((d) => (
                  <li key={d.field} className="text-sm font-medium text-ink">
                    {d.text}
                  </li>
                ))}
              </ul>
            </section>
            <section className={cx("rounded-lg px-3.5 py-3", preview.impacts.length ? "bg-warn-soft" : "bg-panel-2")}>
              {preview.impacts.length ? (
                <>
                  <p className="flex items-center gap-2 text-sm font-medium text-warn-ink">
                    <TriangleAlert className="size-4 shrink-0" aria-hidden />
                    進行中の {preview.impacts.length} 件の判定が変わります
                  </p>
                  <ul className="mt-2 space-y-2">
                    {preview.impacts.map((i) => (
                      <li key={i.case_no} className="text-sm">
                        <Link to="/cases/$caseNo" params={{ caseNo: i.case_no }} className="font-medium text-ink hover:underline">
                          <span className="font-mono text-xs text-ink-3">{i.case_no}</span> {i.title}
                        </Link>
                        <ul className="mt-0.5 list-disc space-y-0.5 pl-5 text-xs text-ink-2">
                          {i.lines.map((l) => (
                            <li key={l}>{l}</li>
                          ))}
                        </ul>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-xs text-warn-ink">保存すると、各案件の担当者に知らせます。決裁済みの案件は、決裁した時点の判定のまま変わりません。</p>
                </>
              ) : (
                <p className="flex items-center gap-2 text-sm text-ink-2">
                  <CheckCircle2 className="size-4 shrink-0 text-pass-ink" aria-hidden />
                  進行中の案件の判定は変わりません
                </p>
              )}
            </section>
            <label className="block">
              <span className="text-xs text-ink-3">変える理由（変更の記録と監査に残ります）</span>
              <textarea
                rows={2}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="例：納品遅れが続いたため、取引を停止する"
                className="mt-1 w-full resize-none rounded-lg border border-line-2 bg-panel px-3 py-2 text-sm text-ink outline-none placeholder:text-ink-3 focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
              />
            </label>
          </>
        )}
        {save.error && <p role="alert" className="text-sm text-fail-ink">{save.error.message}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={onCancel}>
            やめる
          </Button>
          {!nothing && (
            <Button variant="primary" size="sm" onClick={() => save.mutate()} disabled={!reason.trim() || save.isPending}>
              {save.isPending && <LoaderCircle className="size-3.5 animate-spin" />}
              {reason.trim() ? "保存する" : "理由を書くと保存できます"}
            </Button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {children}
      {check.error && <p role="alert" className="text-sm text-fail-ink">{check.error.message}</p>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <span className="mr-auto text-xs text-ink-3">保存の前に、進行中の案件の判定への影響を確かめます</span>
        <Button variant="ghost" size="sm" onClick={onCancel}>
          やめる
        </Button>
        <Button variant="primary" size="sm" onClick={() => check.mutate()} disabled={empty || check.isPending}>
          {check.isPending ? <LoaderCircle className="size-3.5 animate-spin" /> : <ArrowRight className="size-3.5" />}
          変更を確かめる
        </Button>
      </div>
    </div>
  );
}

/** 保存した後に、その場に残す一言（何が変わって、どこを見ればよいか）。 */
export function SavedNote({ p, onClose }: { p: Schemas["MasterPreviewOut"]; onClose: () => void }) {
  return (
    <div className="appear flex flex-wrap items-start gap-3 rounded-xl bg-pass-soft px-4 py-3 text-sm text-pass-ink">
      <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="font-medium">保存しました：{p.diffs.map((d) => d.text).join("・")}</p>
        {p.impacts.length > 0 && (
          <p className="mt-0.5 text-xs">
            判定が変わった案件：
            {p.impacts.map((i, k) => (
              <span key={i.case_no}>
                {k > 0 && "、"}
                <Link to="/cases/$caseNo" params={{ caseNo: i.case_no }} className="underline-offset-2 hover:underline">
                  {i.case_no}
                </Link>
              </span>
            ))}
            （担当者に知らせました）
          </p>
        )}
      </div>
      <button type="button" onClick={onClose} className="text-xs font-medium hover:underline">
        閉じる
      </button>
    </div>
  );
}

/** 変更の記録（管理者）。 */
export function MasterHistory({ kind, itemKey }: { kind: Kind; itemKey?: string }) {
  const h = useQuery({
    queryKey: ["admin", "masters", "history", kind, itemKey ?? ""],
    queryFn: async () => unwrap(await api.GET("/api/admin/masters/history", { params: { query: { kind, key: itemKey ?? null } } })),
  });
  if (!h.data?.length) return null;
  const show = (v: unknown) => (Array.isArray(v) ? v.join("・") : v === null || v === undefined ? "なし" : String(v));
  return (
    <ul className="space-y-2.5">
      {h.data.map((m, i) => (
        <li key={i} className="text-sm">
          <div className="text-ink">
            {m.label}：{show(m.before)} → {show(m.after)}
          </div>
          <div className="text-xs text-ink-3">
            {formatDateTime(m.at)}・{m.by}・理由「{m.reason}」{m.affected.length > 0 && `・判定が変わった案件 ${m.affected.length} 件`}
          </div>
        </li>
      ))}
    </ul>
  );
}
