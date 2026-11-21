import {
  createRootRouteWithContext,
  createRoute,
  createRouter,
  lazyRouteComponent,
  Link,
  Outlet,
  redirect,
} from "@tanstack/react-router";
import { AppShell } from "@/components/shell/AppShell";
import { CrumbsProvider } from "@/components/shell/crumbs";
import type { useAuth } from "@/lib/auth";
import { CaseDetailPage } from "@/routes/cases/CaseDetailPage";
import { CasesPage } from "@/routes/cases/CasesPage";
import { DashboardPage } from "@/routes/DashboardPage";
import { LoginPage } from "@/routes/LoginPage";
import { Logo } from "@/components/ui/Logo";


// よく使う画面（ホーム・案件）以外は、開くときに読み込む（最初の読み込みを軽く。リンクに触れた時点で先読み）
const UsersPage = lazyRouteComponent(() => import("@/routes/admin/UsersPage"), "UsersPage");
const ReviewPage = lazyRouteComponent(() => import("./routes/cases/quotes/ReviewPage"), "ReviewPage");
const BudgetsPage = lazyRouteComponent(() => import("@/routes/masters/BudgetsPage"), "BudgetsPage");
const SimulatorPage = lazyRouteComponent(() => import("@/routes/simulator/SimulatorPage"), "SimulatorPage");
const ProductsPage = lazyRouteComponent(() => import("@/routes/masters/ProductsPage"), "ProductsPage");
const ApprovalTiersPage = lazyRouteComponent(() => import("@/routes/masters/ApprovalTiersPage"), "ApprovalTiersPage");
const AuditPage = lazyRouteComponent(() => import("@/routes/admin/AuditPage"), "AuditPage");
const SystemPage = lazyRouteComponent(() => import("@/routes/admin/SystemPage"), "SystemPage");
const SupplierDetailPage = lazyRouteComponent(() => import("@/routes/masters/SupplierDetailPage"), "SupplierDetailPage");
const SuppliersPage = lazyRouteComponent(() => import("@/routes/masters/SuppliersPage"), "SuppliersPage");

type RouterContext = { auth: ReturnType<typeof useAuth> };

/** 見つからないページ：行き先を 2 つだけ示す */
function NotFound() {
  return (
    <div className="grid min-h-dvh place-items-center bg-frame px-4">
      <div className="page-enter w-full max-w-sm rounded-2xl bg-panel p-8 text-center shadow-lift">
        <div className="flex justify-center">
          <Logo size={32} />
        </div>
        <p className="num mt-6 text-xs font-medium tracking-wide text-ink-3">404</p>
        <h1 className="mt-1 text-lg font-semibold text-ink">ページが見つかりません</h1>
        <p className="mt-2 text-sm text-ink-2">URL が変わったか、削除された可能性があります。</p>
        <div className="mt-6 flex justify-center gap-2">
          <Link to="/" className="press inline-flex h-9 items-center rounded-lg bg-accent px-4 text-sm font-medium text-on-accent hover:bg-accent-hover">
            ホームへ
          </Link>
          <Link to="/cases" className="press inline-flex h-9 items-center rounded-lg px-4 text-sm font-medium text-ink-2 ring-1 ring-line-2 hover:bg-panel-2 hover:text-ink">
            案件の一覧
          </Link>
        </div>
      </div>
    </div>
  );
}

const root = createRootRouteWithContext<RouterContext>()({
  component: Outlet,
  notFoundComponent: NotFound,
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

type RouteComponent = NonNullable<Parameters<typeof createRoute>[0]["component"]>;
const page = <P extends string>(path: P, component: RouteComponent) =>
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
