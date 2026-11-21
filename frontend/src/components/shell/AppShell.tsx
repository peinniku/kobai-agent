import { useRouterState } from "@tanstack/react-router";
import { Dialog } from "radix-ui";
import { type ReactNode, useEffect, useState } from "react";
import { Toaster } from "sonner";
import { useAuth } from "@/lib/auth";
import { cx } from "@/lib/cx";
import { useLiveStream } from "@/lib/live";
import { useMedia, WIDE_QUERY } from "@/lib/media";
import { useNoticeToast } from "./Notifications";
import { useCrumbsValue } from "./crumbs";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";

const KEY = "kobai.sidebar.collapsed";

function readCollapsed() {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

// 案件のワークスペース（比較と申請書を横に並べる）は広く使う
const WORKSPACE = /^\/cases\/[^/]+(\/application)?\/?$/;

export function AppShell({ children }: { children: ReactNode }) {
  const crumbs = useCrumbsValue();
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const wide = useMedia(WIDE_QUERY);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  // キーボードで開閉したときは動かさない（何度も押す操作に動きは邪魔）
  const [instant, setInstant] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const { user } = useAuth();
  const onNotice = useNoticeToast();
  useLiveStream(user?.id ?? null, onNotice);

  const toggle = (viaKeyboard = false) => {
    setInstant(viaKeyboard);
    setCollapsed((c) => {
      try {
        localStorage.setItem(KEY, c ? "0" : "1");
      } catch {
        /* 保存できなくても、このページの間は切り替わる */
      }
      return !c;
    });
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "\\" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        toggle(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="flex min-h-dvh bg-frame">
      {/* トースト：広い画面では右下（操作バーの上）に出し、見出しや段階の印を隠さない。スマホは上のバーの下に */}
      <Toaster
        position={wide ? "bottom-right" : "top-center"}
        offset={{ bottom: 96, right: 24 }}
        mobileOffset={{ top: 56, left: 12, right: 12 }}
        gap={8}
        visibleToasts={3}
        toastOptions={{
          classNames: {
            toast: "!rounded-xl !border-line !bg-panel !text-ink !shadow-pop !font-sans",
            description: "!text-ink-3",
            success: "[&_[data-icon]]:!text-pass-ink",
          },
        }}
      />
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-panel focus:px-3 focus:py-2">
        本文へ移動
      </a>
      <aside
        className={cx(
          "sticky top-0 hidden h-dvh shrink-0 overflow-x-hidden lg:block",
          !instant && "transition-[width] duration-200 ease-[var(--ease-out)]",
          collapsed ? "w-[64px]" : "w-[244px]",
        )}
      >
        <Sidebar collapsed={collapsed} onToggle={() => toggle(false)} />
      </aside>
      <Dialog.Root open={drawer} onOpenChange={setDrawer}>
        <Dialog.Portal>
          <Dialog.Overlay className="drawer-overlay fixed inset-0 z-40 bg-ink/25 lg:hidden" />
          <Dialog.Content className="drawer fixed inset-y-0 left-0 z-50 w-[272px] bg-frame shadow-pop lg:hidden">
            <Dialog.Title className="sr-only">メニュー</Dialog.Title>
            <Sidebar collapsed={false} onNavigate={() => setDrawer(false)} />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      {/* 内容は窓の地から一段浮いた面に載せる（デスクトップ） */}
      <div className="flex min-w-0 flex-1 flex-col bg-bg lg:my-2 lg:mr-2 lg:rounded-2xl lg:shadow-card lg:ring-1 lg:ring-line">
        <Topbar crumbs={crumbs} onMenu={() => setDrawer(true)} />
        <main id="main" className={cx("mx-auto w-full flex-1 px-4 pt-2 sm:px-8", WORKSPACE.test(pathname) ? "max-w-[1760px] pb-4" : "max-w-[1400px] pb-16")}>
          {/* 画面が替わったときだけ入りの動き（検索条件の切り替えでは動かさない） */}
          <div key={pathname} className="page-enter">
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
