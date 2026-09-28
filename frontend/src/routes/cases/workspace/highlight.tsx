import { createContext, type ReactNode, useCallback, useContext, useMemo, useState } from "react";

/** 申請書の根拠の番号から、比較表の該当のセル（見積 × 行）へ。 */
export type CellTarget = { quote: string | null; row: string | null; fact: string };

// 事実の欄（facts.py の field）→ 比較表の行
const ROW_OF: Record<string, string> = { cost: "cost", budget: "budget", arrival: "arrival", supplier: "supplier", requirement: "req" };

type Ctx = { target: CellTarget | null; point: (fact: { id: string; quote_id?: string | null; field?: string | null } | null) => void };

const HighlightCtx = createContext<Ctx>({ target: null, point: () => {} });

export function HighlightProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<CellTarget | null>(null);
  const point = useCallback<Ctx["point"]>((f) => {
    setTarget(f ? { fact: f.id, quote: f.quote_id ?? null, row: f.field ? (ROW_OF[f.field] ?? null) : null } : null);
  }, []);
  const value = useMemo(() => ({ target, point }), [target, point]);
  return <HighlightCtx.Provider value={value}>{children}</HighlightCtx.Provider>;
}

export const useHighlight = () => useContext(HighlightCtx);

/** そのセルが、いま指されている根拠か */
export function isPointed(t: CellTarget | null, quote: string, row: string): boolean {
  return Boolean(t && t.quote === quote && t.row === row);
}
