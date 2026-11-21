import { formatNumber } from "@/lib/format";
import { formatLabel } from "@/routes/cases/quotes/model";

/** 案件の出来事を 1 文に（案件の経過・監査の一覧・CSV で同じ文を使う）。 */

const TIER_SHORT: Record<string, string> = { T1: "課長", T2: "部長", T3: "本部長", T4: "取締役" };

export type EventLike = { type: string; data: Record<string, unknown> };

export function describeEvent(e: EventLike): string {
  const d = e.data;
  const tier = (k: string, fallback = "決裁者") => TIER_SHORT[String(d[k])] ?? fallback;
  switch (e.type) {
    case "case.requested":
      return "購買依頼を受け付けました";
    case "case.assigned":
      return "購買担当を割り当てました";
    case "quote.received":
      return `見積の原本が届きました（${formatLabel(null, String(d.file ?? ""))}）`;
    case "quote.read":
      return d.ok ? `見積を読み取りました${d.supplier_name ? `（${String(d.supplier_name)}）` : ""}` : "見積を自動で読み取れませんでした";
    case "quote.confirmed":
      return `見積 ${String(d.quote)} を確認して比較に入れました`;
    case "quote.cancelled":
      return `見積 ${String(d.quote)} を取り消しました`;
    case "quote.restored":
      return `見積 ${String(d.quote)} を元に戻しました`;
    case "selection.changed":
      return d.quote ? `発注先を ${String(d.quote)} にしました` : "発注先を推薦に戻しました";
    case "rfq.sent":
      return `${(d.suppliers as string[] | undefined)?.length ?? 0} 社に見積を依頼しました`;
    case "rfq.reminded":
      return `${(d.suppliers as string[] | undefined)?.length ?? 0} 社に見積を催促しました（新しい期限 ${String(d.due_on ?? "").slice(5).replace("-", "/")}）`;
    case "rfq.overdue":
      return `見積の回答期限を過ぎました（${String(d.supplier_name ?? "")}）`;
    case "mail.received":
      // 件名をそのまま並べず、何のメールかを短く
      return d.kind === "quote" ? "見積のメールが届きました" : d.kind === "answer" ? "照会の回答が届きました" : d.kind === "decline" ? "辞退のメールが届きました" : "メールが届きました";
    case "mail.assigned":
      return "振り分け待ちのメールをこの案件に入れました";
    case "inquiry.sent":
      return `${(d.quotes as string[] | undefined)?.length ?? 0} 社に照会しました`;
    case "inquiry.answered": {
      const got = (d.applied as string[] | undefined) ?? [];
      return got.length ? `照会の回答で${got.join("・")}を補いました` : "照会の回答が届きました（読めない項目あり）";
    }
    case "inquiry.undone":
      return `照会の回答で補った値を取り消しました（${String(d.quote)}）`;
    case "application.started":
      return "申請書を作り始めました";
    case "application.submitted":
      return `申請書（v${String(d.version)}）を提出しました`;
    case "application.withdrawn":
      return "提出を取り下げました";
    case "approval.step_approved":
      return `${tier("tier")}が承認し、${tier("next", "次の決裁者")}へ回しました`;
    case "approval.returned":
      return `${tier("tier")}が差し戻しました（${String(d.comment ?? "")}）`;
    case "approval.approved":
      return `${tier("tier")}が承認しました（${formatNumber(Number(d.amount))}円）`;
    default:
      if (e.type.startsWith("admin.")) return `管理者が直しました：${String(d.label ?? "")}（理由：${String(d.reason ?? "")}）`;
      if (e.type.startsWith("master.")) return `マスタを変えました：${String(d.label ?? "")}`;
      return e.type;
  }
}
