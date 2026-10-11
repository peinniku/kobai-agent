import { Menu } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { cx } from "@/lib/cx";
import { NotificationBell } from "./Notifications";

/** 上部バー。スクロールしたときだけ下に細い線を出して、内容と分ける。 */
export function Topbar({ crumbs, onMenu }: { crumbs: ReactNode; onMenu: () => void }) {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 4);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  return (
    <header
      className={cx(
        "sticky top-0 z-20 flex h-14 items-center gap-3 bg-bg/85 px-4 backdrop-blur-md transition-shadow duration-200 sm:px-8",
        scrolled ? "shadow-[0_1px_0_var(--line)]" : "lg:rounded-t-2xl",
      )}
    >
      <button type="button" onClick={onMenu} aria-label="メニューを開く" className="press -ml-1 rounded-lg p-1.5 text-ink-2 hover:bg-sunken lg:hidden">
        <Menu className="size-5" />
      </button>
      <div className="min-w-0 flex-1 truncate text-sm text-ink-3">{crumbs}</div>
      <NotificationBell />
    </header>
  );
}
