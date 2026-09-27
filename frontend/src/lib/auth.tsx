import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo } from "react";
import { api, type Schemas, setUnauthorizedHandler, tokenStore, unwrap } from "@/api/client";

export type Me = Schemas["UserOut"];
export type Role = "buyer" | "approver" | "requester" | "admin";

type AuthState = {
  user: Me | null;
  loading: boolean;
  login: (login: string, password: string) => Promise<Me>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const me = useQuery({
    queryKey: ["me"],
    queryFn: async () => unwrap(await api.GET("/api/auth/me")),
    enabled: tokenStore.get() !== null,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });

  // 他人のデータが残らないよう、利用者が変わるときは「me」以外のキャッシュを捨てる。
  // （qc.clear() だと me を見ている useQuery が古いクエリを握ったままになる）
  const dropOthers = useCallback(
    () => qc.removeQueries({ predicate: (query) => query.queryKey[0] !== "me" }),
    [qc],
  );

  const clear = useCallback(() => {
    tokenStore.clear();
    dropOthers();
    qc.setQueryData(["me"], null);
  }, [qc, dropOthers]);

  useEffect(() => setUnauthorizedHandler(clear), [clear]);

  const login = useCallback(
    async (loginId: string, password: string) => {
      const res = unwrap(await api.POST("/api/auth/login", { body: { login: loginId, password } }));
      tokenStore.set(res.token);
      dropOthers();
      qc.setQueryData(["me"], res.user);
      return res.user;
    },
    [qc, dropOthers],
  );

  const logout = useCallback(async () => {
    try {
      await api.POST("/api/auth/logout");
    } finally {
      clear();
    }
  }, [clear]);

  const value = useMemo<AuthState>(
    () => ({
      user: me.data ?? null,
      loading: tokenStore.get() !== null && me.isPending,
      login,
      logout,
    }),
    [me.data, me.isPending, login, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth は AuthProvider の中で使う");
  return ctx;
}

export const ROLE_LABEL: Record<Role, string> = {
  buyer: "購買担当",
  approver: "決裁者",
  requester: "依頼者",
  admin: "システム管理者",
};
