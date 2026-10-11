import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, LoaderCircle, ShieldCheck, TriangleAlert } from "lucide-react";
import { Popover } from "radix-ui";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { api, type Schemas, unwrap } from "@/api/client";
import { Button } from "@/components/ui/Button";

type Option = Schemas["CorrectionOptionOut"];

/**
 * 管理者の状態是正（docs/m6_operations.md §5.2）。いまの状態で使える操作だけを出す。
 * 選ぶ → 何が起きるかを読む → 理由を書く → 実行、の順。終わったら何をしたかを知らせる。
 */
export function AdminActions({ caseNo }: { caseNo: string }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<Option | null>(null);
  const [reason, setReason] = useState("");
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  // 操作を選んだら、次に書く理由の欄へ（押した後に何をすればよいか迷わせない）
  useEffect(() => {
    if (picked) reasonRef.current?.focus();
  }, [picked]);
  const options = useQuery({
    queryKey: ["case", caseNo, "corrections"],
    queryFn: async () => unwrap(await api.GET("/api/admin/cases/{case_no}/corrections", { params: { path: { case_no: caseNo } } })),
    enabled: open,
  });
  const run = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/admin/cases/{case_no}/corrections", {
          params: { path: { case_no: caseNo } },
          body: { action: picked!.action, target: picked!.target, reason },
        }),
      ),
    onSuccess: (o) => {
      setOpen(false);
      setPicked(null);
      setReason("");
      toast.success(`直しました：${o.label}`, { description: "経過に記録し、担当者に知らせました" });
      void qc.invalidateQueries({ queryKey: ["case", caseNo] });
      void qc.invalidateQueries({ queryKey: ["cases"] });
    },
  });

  return (
    <Popover.Root
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          setPicked(null);
          run.reset();
        }
      }}
    >
      <Popover.Trigger asChild>
        <Button variant="ghost" size="sm">
          <ShieldCheck className="size-3.5" />
          管理者の操作
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={6} collisionPadding={12} className="pop z-50 w-[min(400px,calc(100vw-24px))] rounded-xl border border-line bg-panel p-1.5 shadow-pop">
          {!picked ? (
            <>
              <p className="px-2.5 pt-1.5 pb-2 text-xs text-ink-3">止まった案件を直す操作です。どれも理由を残し、担当者に知らせます。</p>
              {options.isPending ? (
                <p className="flex items-center gap-2 px-2.5 py-3 text-sm text-ink-2">
                  <LoaderCircle className="size-4 animate-spin" />
                  いまできる操作を調べています
                </p>
              ) : !options.data?.length ? (
                <p className="px-2.5 py-3 text-sm text-ink-2">いまこの案件で直せることはありません。</p>
              ) : (
                <ul>
                  {options.data.map((o) => (
                    <li key={`${o.action}-${o.target ?? ""}`}>
                      <button type="button" onClick={() => setPicked(o)} className="w-full rounded-lg px-2.5 py-2 text-left transition-colors duration-150 hover:bg-panel-2">
                        <span className="block text-sm text-ink">{o.label}</span>
                        <span className="block text-xs text-ink-3">{o.effect}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          ) : (
            <form
              className="space-y-3 p-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (reason.trim()) run.mutate();
              }}
            >
              <button type="button" onClick={() => setPicked(null)} className="inline-flex items-center gap-1 text-xs text-ink-2 hover:text-ink">
                <ChevronLeft className="size-3.5" aria-hidden />
                ほかの操作を選ぶ
              </button>
              <p className="text-sm font-semibold text-ink">{picked.label}</p>
              <p className="flex gap-2 rounded-lg bg-warn-soft px-3 py-2 text-xs leading-5 text-warn-ink">
                <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                {picked.effect}
              </p>
              <label className="block">
                <span className="text-xs text-ink-3">理由（経過と監査に残り、担当者にも届きます）</span>
                <textarea
                  ref={reasonRef}
                  rows={3}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="例：担当者が休暇中のため、承認待ちを止めて差し替える"
                  className="mt-1 w-full resize-none rounded-lg border border-line-2 bg-panel px-3 py-2 text-sm text-ink outline-none placeholder:text-ink-3 focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent-line"
                />
              </label>
              {run.error && <p role="alert" className="text-sm text-fail-ink">{run.error.message}</p>}
              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(false)}>
                  やめる
                </Button>
                <Button type="submit" variant="primary" size="sm" disabled={!reason.trim() || run.isPending}>
                  {run.isPending && <LoaderCircle className="size-3.5 animate-spin" />}
                  実行する
                </Button>
              </div>
            </form>
          )}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
