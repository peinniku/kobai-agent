import { createContext, type ReactNode, useContext, useEffect, useState } from "react";

const SetCrumbs = createContext<(n: ReactNode) => void>(() => {});
const CrumbsValue = createContext<ReactNode>(null);

/** 画面ごとのパンくずを上部バーへ渡すための仕組み。 */
export function CrumbsProvider({ children }: { children: ReactNode }) {
  const [crumbs, setCrumbs] = useState<ReactNode>(null);
  return (
    <SetCrumbs.Provider value={setCrumbs}>
      <CrumbsValue.Provider value={crumbs}>{children}</CrumbsValue.Provider>
    </SetCrumbs.Provider>
  );
}

export const useCrumbsValue = () => useContext(CrumbsValue);

/** 画面側で呼ぶ：パンくずの項目を渡す。key が変わったときだけ更新する。 */
export function useCrumbs(items: ReactNode[], key: string) {
  const set = useContext(SetCrumbs);
  // items は毎回新しい配列になるので、呼び出し側が渡す key で更新を決める
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => set(<Crumbs items={items} />), [key, set]);
}

function Crumbs({ items }: { items: ReactNode[] }) {
  return (
    <nav aria-label="パンくず" className="flex items-center gap-2 truncate">
      {items.map((it, i) => (
        <span key={i} className="flex items-center gap-2">
          {i > 0 && <span aria-hidden className="text-line-strong">/</span>}
          <span className={i === items.length - 1 ? "font-medium text-ink" : ""}>{it}</span>
        </span>
      ))}
    </nav>
  );
}
