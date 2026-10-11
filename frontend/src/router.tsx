import {
  createRootRouteWithContext,
  createRoute,
  createRouter,
  Link,
  Outlet,
  redirect,
} from "@tanstack/react-router";
import { AppShell } from "@/components/shell/AppShell";
import { CrumbsProvider } from "@/components/shell/crumbs";
import { EmptyState } from "@/components/ui/States";
import type { useAuth } from "@/lib/auth";
import { UsersPage } from "@/routes/admin/UsersPage";
import { ReviewPage } from "./routes/cases/quotes/ReviewPage";
import { CaseDetailPage } from "@/routes/cases/CaseDetailPage";
import { CasesPage } from "@/routes/cases/CasesPage";
import { DashboardPage } from "@/routes/DashboardPage";
import { LoginPage } from "@/routes/LoginPage";
import { BudgetsPage } from "@/routes/masters/BudgetsPage";
import { SimulatorPage } from "@/routes/simulator/SimulatorPage";
import { ProductsPage } from "@/routes/masters/ProductsPage";
import { ApprovalTiersPage } from "@/routes/masters/ApprovalTiersPage";
import { AuditPage } from "@/routes/admin/AuditPage";
import { SystemPage } from "@/routes/admin/SystemPage";
import { SupplierDetailPage } from "@/routes/masters/SupplierDetailPage";
import { SuppliersPage } from "@/routes/masters/SuppliersPage";

type RouterContext = { auth: ReturnType<typeof useAuth> };

const root = createRootRouteWithContext<RouterContext>()({
  component: Outlet,
  notFoundComponent: () => (
    <EmptyState title="ページが見つかりません" action={<Link to="/" className="text-sm font-medium text-ink underline underline-offset-4">ホームへ</Link>}>
      URL が変わったか、削除された可能性があります。
    </EmptyState>
  ),
});

const login = createRoute({
  getParentRoute: () => root,
  path: "/login",
  // ログイン後に元の画面へ戻れるよう、行き先を持ち回る（同じサイト内のパスだけ許す）
  validateSearch: (s: Record<string, unknown>): { redirect?: string } => ({
    redirect: typeof s.redirect === "string" && s.redirect.startsWith("/") && !s.redirect.startsWith("//") ? s.redirect : undefined,
  }),
  beforeLoad: ({ context, search }) => {
    if (context.auth?.user) throw redirect({ to: search.redirect ?? "/" });
  },
  component: LoginPage,
});

/** ログイン後の画面。未ログインならログイン画面へ。 */
const app = createRoute({
  getParentRoute: () => root,
  id: "app",
  beforeLoad: ({ context, location }) => {
    if (!context.auth?.user) {
      const back = location.href === "/" ? undefined : location.href;
      throw redirect({ to: "/login", search: { redirect: back } });
    }
  },
  component: () => (
    <CrumbsProvider>
      <AppShell>
        <Outlet />
      </AppShell>
    </CrumbsProvider>
  ),
});

const page = <P extends string>(path: P, component: () => React.ReactNode) =>
  createRoute({ getParentRoute: () => app, path, component });

const dashboard = page("/", DashboardPage);
const cases = page("cases", CasesPage);
const caseDetail = page("cases/$caseNo", () => <CaseDetailPage />);
const quoteReview = page("cases/$caseNo/quotes/$key", ReviewPage);
const application = page("cases/$caseNo/application", () => <CaseDetailPage openApplication />);
const suppliers = page("suppliers", SuppliersPage);
const supplierDetail = page("suppliers/$code", SupplierDetailPage);
const budgets = page("budgets", BudgetsPage);
const simulator = page("simulator", SimulatorPage);
const products = page("products", ProductsPage);
const approvalTiers = page("approval-tiers", ApprovalTiersPage);
const adminUsers = createRoute({
  getParentRoute: () => app,
  path: "admin/users",
  beforeLoad: ({ context }) => {
    if (context.auth.user?.role !== "admin") throw redirect({ to: "/" });
  },
  component: UsersPage,
});

const adminAudit = createRoute({
  getParentRoute: () => app,
  path: "admin/audit",
  beforeLoad: ({ context }) => {
    if (context.auth.user?.role !== "admin") throw redirect({ to: "/" });
  },
  component: AuditPage,
});

const adminSystem = createRoute({
  getParentRoute: () => app,
  path: "admin/system",
  beforeLoad: ({ context }) => {
    if (context.auth.user?.role !== "admin") throw redirect({ to: "/" });
  },
  component: SystemPage,
});

const routeTree = root.addChildren([
  login,
  app.addChildren([dashboard, cases, caseDetail, quoteReview, application, suppliers, supplierDetail, budgets, products, approvalTiers, simulator, adminUsers, adminAudit, adminSystem]),
]);

export const router = createRouter({
  routeTree,
  context: { auth: undefined as unknown as RouterContext["auth"] },
  defaultPreload: "intent",
  scrollRestoration: true,
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
