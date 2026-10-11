import { Activity, Building2, FileText, Home, type LucideIcon, Package, ScrollText, Stamp, Store, Users, Wallet } from "lucide-react";
import type { Role } from "@/lib/auth";

export type NavItem = { to: string; label: string; icon: LucideIcon; roles?: Role[] };
export type NavGroup = { label: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    label: "業務",
    items: [
      { to: "/", label: "ホーム", icon: Home },
      { to: "/cases", label: "案件", icon: FileText },
    ],
  },
  {
    label: "マスタ",
    items: [
      { to: "/suppliers", label: "仕入先", icon: Building2 },
      { to: "/products", label: "品目", icon: Package },
      { to: "/budgets", label: "予算", icon: Wallet },
      { to: "/approval-tiers", label: "決裁区分", icon: Stamp },
    ],
  },
  {
    label: "デモ",
    items: [{ to: "/simulator", label: "仕入先シミュレータ", icon: Store }],
  },
  {
    label: "管理",
    items: [
      { to: "/admin/system", label: "システム状態", icon: Activity, roles: ["admin"] },
      { to: "/admin/audit", label: "監査", icon: ScrollText, roles: ["admin"] },
      { to: "/admin/users", label: "アカウント", icon: Users, roles: ["admin"] },
    ],
  },
];

export function navFor(role: Role): NavGroup[] {
  return NAV.map((g) => ({ ...g, items: g.items.filter((i) => !i.roles || i.roles.includes(role)) })).filter((g) => g.items.length > 0);
}
