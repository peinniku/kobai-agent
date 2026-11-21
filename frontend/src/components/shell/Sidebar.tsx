import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import { ChevronsUpDown, LogOut, Moon, PanelLeft, Sun } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useLayoutEffect, useRef, useState } from "react";
import { ROLE_LABEL, type Role, useAuth } from "@/lib/auth";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";
import { type Theme, useTheme } from "@/lib/theme";
import { Logo } from "../ui/Logo";
import { Tip } from "../ui/Tooltip";
import { navFor } from "./nav";

const OPEN = new Set(["received", "collecting", "comparing", "inquiring", "drafting", "pending_approval", "returned"]);
const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
export const TOGGLE_KEY_LABEL = isMac ? "⌘ \\" : "Ctrl \\";

export function Avatar({ name, size = 28 }: { name: string; size?: number }) {
  return (
    <span
      aria-hidden
      className="grid shrink-0 place-items-center rounded-full bg-accent-soft font-semibold text-accent-ink ring-1 ring-accent-line"
      style={{ width: size, height: size, fontSize: size * 0.42 }}
    >
      {name.slice(0, 1)}
    </span>
  );
}

/** テーマの切り替え。対応ブラウザでは画面全体を溶かすように替える */
function switchTheme(set: (t: Theme) => void, next: Theme) {
  const doc = document as Document & { startViewTransition?: (cb: () => void) => { finished: Promise<void> } };
  if (!doc.startViewTransition) return set(next);
  const root = document.documentElement;
  root.dataset.vt = "theme"; // この遷移の間だけ、画面全体を溶かす
  void doc.startViewTransition(() => set(next)).finished.finally(() => delete root.dataset.vt);
}

/** 現在地の白い面。項目の間を滑って移る（初回と開閉の直後は動かさず、その場に置く） */
function useActivePill(deps: unknown[]) {
  const listRef = useRef<HTMLDivElement>(null);
  const [pill, setPill] = useState<{ y: number; h: number; animate: boolean } | null>(null);
  useLayoutEffect(() => {
    const place = (animate: boolean) => {
      const list = listRef.current;
      const el = list?.querySelector<HTMLElement>('a[data-status="active"]');
      if (!list || !el) return setPill(null);
      // offsetTop は整数に丸まるので、小数まで合わせる
      const r = el.getBoundingClientRect();
      const y = r.top - list.getBoundingClientRect().top + list.scrollTop;
      setPill((prev) => ({ y, h: r.height, animate: animate && prev !== null }));
    };
    place(true);
    const ro = new ResizeObserver(() => place(false));
    if (listRef.current) ro.observe(listRef.current);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return [listRef, pill] as const;
}

function ToggleButton({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const label = collapsed ? "メニューを広げる" : "メニューを畳む";
  return (
    <Tip
      content={
        <span>
          {label}
          <kbd className="ml-1.5 font-mono opacity-70">{TOGGLE_KEY_LABEL}</kbd>
        </span>
      }
      side={collapsed ? "right" : "bottom"}
    >
      <button
        type="button"
        onClick={onToggle}
        aria-label={label}
        aria-keyshortcuts={isMac ? "Meta+\\" : "Control+\\"}
        className="press grid size-8 shrink-0 place-items-center rounded-lg text-nav-ink transition-colors duration-150 hover:bg-nav-hover hover:text-nav-ink-strong"
      >
        <PanelLeft className="size-4" />
      </button>
    </Tip>
  );
}

export function Sidebar({ collapsed, onToggle, onNavigate }: { collapsed: boolean; onToggle?: () => void; onNavigate?: () => void }) {
  const { user, logout } = useAuth();
  const [theme, setTheme] = useTheme();
  const navigate = useNavigate();
  const cases = useQuery({ ...q.cases(), enabled: Boolean(user) });
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const [listRef, pill] = useActivePill([pathname, collapsed, user?.role]);
  if (!user) return null;
  const openCount = (cases.data ?? []).filter((c) => OPEN.has(c.status) && (user.role !== "buyer" || c.buyer?.id === user.id)).length;

  return (
    <nav aria-label="メインメニュー" className="flex h-full flex-col px-3 py-3 text-nav-ink">
      {/* 見出し：ロゴと、メニューの開閉（上に置いて手が届きやすく） */}
      {collapsed ? (
        <div className="mb-4 flex flex-col items-center gap-2 pt-1">
          <Logo size={26} />
          {onToggle && <ToggleButton collapsed onToggle={onToggle} />}
        </div>
      ) : (
        <div className="mb-5 flex h-10 items-center gap-2.5 pl-1.5">
          <Logo size={28} />
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate text-[13.5px] font-semibold tracking-[-0.01em] text-nav-ink-strong">購買稟議アシスタント</div>
            <div className="truncate text-2xs text-nav-ink">朝凪精密工業 調達部</div>
          </div>
          {onToggle && <ToggleButton collapsed={false} onToggle={onToggle} />}
        </div>
      )}

      <div ref={listRef} className="relative flex-1 space-y-5 overflow-y-auto">
        {pill && (
          <span
            aria-hidden
            className={cx(
              "absolute inset-x-0 top-0 rounded-lg bg-nav-active shadow-card",
              pill.animate && "transition-[transform,height] duration-[260ms] ease-[var(--ease-out)]",
            )}
            style={{ height: pill.h, transform: `translateY(${pill.y}px)` }}
          />
        )}
        {navFor(user.role as Role).map((g) => (
          <div key={g.label}>
            {!collapsed && <div className="mb-1 px-2.5 text-2xs font-medium tracking-[0.04em] text-nav-ink/75">{g.label}</div>}
            <ul className="space-y-0.5">
              {g.items.map((item) => (
                <li key={item.to}>
                  <Link
                    to={item.to}
                    onClick={onNavigate}
                    activeOptions={{ exact: item.to === "/" }}
                    title={collapsed ? item.label : undefined}
                    className={cx(
                      "relative flex h-9 items-center gap-2.5 rounded-lg text-sm transition-[background-color,color] duration-150 hover:text-nav-ink-strong",
                      "not-data-[status=active]:hover:bg-nav-hover",
                      collapsed ? "justify-center" : "px-2.5",
                      "data-[status=active]:font-medium data-[status=active]:text-nav-ink-strong",
                    )}
                  >
                    <item.icon className="size-[17px] shrink-0" aria-hidden />
                    {!collapsed && <span className="fade-in flex-1 truncate">{item.label}</span>}
                    {!collapsed && item.to === "/cases" && openCount > 0 && (
                      <span className="num px-1 text-xs text-nav-ink" aria-label={`進行中 ${openCount} 件`}>
                        {openCount}
                      </span>
                    )}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>

      <DropdownMenu.Root>
        <DropdownMenu.Trigger
          className={cx("mt-3 flex w-full items-center gap-2.5 rounded-lg py-1.5 text-left transition-colors duration-150 hover:bg-nav-hover", collapsed ? "justify-center" : "px-1.5")}
          aria-label="アカウントのメニュー"
        >
          <Avatar name={user.name} />
          {!collapsed && (
            <>
              <span className="min-w-0 flex-1 leading-tight">
                <span className="block truncate text-sm font-medium text-nav-ink-strong">{user.name}</span>
                <span className="block truncate text-2xs text-nav-ink">{user.title}</span>
              </span>
              <ChevronsUpDown className="size-3.5 text-nav-ink" aria-hidden />
            </>
          )}
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content side="top" align="start" sideOffset={8} className="pop z-50 min-w-60 rounded-xl border border-line bg-panel p-1.5 shadow-pop">
            <div className="px-2.5 py-2">
              <div className="text-sm font-medium text-ink">{user.name}</div>
              <div className="text-xs text-ink-3">
                {user.department_name}・{ROLE_LABEL[user.role as Role]}
              </div>
            </div>
            <DropdownMenu.Separator className="my-1 h-px bg-line" />
            <DropdownMenu.Item
              onSelect={() => switchTheme(setTheme, theme === "dark" ? "light" : "dark")}
              className="flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-ink outline-none data-[highlighted]:bg-sunken"
            >
              {theme === "dark" ? <Sun className="size-4 text-ink-3" /> : <Moon className="size-4 text-ink-3" />}
              {theme === "dark" ? "ライトにする" : "ダークにする"}
            </DropdownMenu.Item>
            <DropdownMenu.Item
              onSelect={async () => {
                await logout();
                navigate({ to: "/login" });
              }}
              className="flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-ink outline-none data-[highlighted]:bg-sunken"
            >
              <LogOut className="size-4 text-ink-3" /> ログアウト
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
    </nav>
  );
}
