import { useQuery } from "@tanstack/react-query";
import { q } from "./queries";

/** 業務上の「今日」はサーバーに合わせる（デモやテストで日付を固定できるように）。 */
export function useToday(): string {
  const h = useQuery(q.health());
  if (h.data) return h.data.today;
  const now = new Date();
  const tokyo = new Date(now.toLocaleString("en-US", { timeZone: "Asia/Tokyo" }));
  return `${tokyo.getFullYear()}-${String(tokyo.getMonth() + 1).padStart(2, "0")}-${String(tokyo.getDate()).padStart(2, "0")}`;
}
