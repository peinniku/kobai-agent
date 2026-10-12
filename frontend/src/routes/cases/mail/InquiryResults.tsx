import { CircleHelp, MailCheck, Undo2 } from "lucide-react";
import { Button } from "@/components/ui/Button";
import type { InquirySession } from "./useInquiry";

const shortName = (n: string) => n.replace(/(株式会社|合同会社|有限会社)/g, "").trim();

/** 照会の回答で補った値（取り消せる）と、読めなかった回答（人が確かめる）。比較表の上に出す。 */
export function InquiryResults({ inq, canEdit }: { inq: InquirySession; canEdit: boolean }) {
  const rows = inq.state?.inquiries.filter((i) => i.status === "applied" || i.status === "unclear") ?? [];
  if (!rows.length) return null;
  return (
    <section aria-label="照会の回答" className="space-y-2">
      {rows.map((i) => (
        <div key={i.id} className="reveal flex flex-wrap items-start gap-x-3 gap-y-2 rounded-xl bg-panel px-4 py-3 shadow-card">
          {i.applied.length ? (
            <MailCheck className="mt-0.5 size-4 shrink-0 text-pass-ink" aria-hidden />
          ) : (
            <CircleHelp className="mt-0.5 size-4 shrink-0 text-warn-ink" aria-hidden />
          )}
          <div className="min-w-0 flex-1 basis-64 text-sm">
            {i.applied.length > 0 && (
              <p className="text-ink">
                照会の回答で、{shortName(i.supplier_name)}の<b className="font-semibold">{i.applied.map((a) => a.label).join("・")}</b>を補いました
              </p>
            )}
            {i.applied.map((a) => (
              <p key={a.path} className="mt-0.5 text-xs text-ink-3">
                「{a.quote}」
              </p>
            ))}
            {i.unclear.length > 0 && (
              <p className="mt-0.5 text-warn-ink">
                {shortName(i.supplier_name)}の回答から読めない項目があります（{i.unclear.map((u) => u.why).join("、")}）。右のメールで回答を確かめてください
              </p>
            )}
          </div>
          {canEdit && i.status === "applied" && (
            <Button size="sm" variant="ghost" onClick={() => inq.undo.mutate(i.id)} disabled={inq.undo.isPending}>
              <Undo2 className="size-3.5" />
              取り消す
            </Button>
          )}
        </div>
      ))}
    </section>
  );
}
