import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Avatar } from "@/components/shell/Sidebar";
import { Button } from "@/components/ui/Button";
import { Logo } from "@/components/ui/Logo";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { ROLE_LABEL, type Role, useAuth } from "@/lib/auth";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";

const ROLE_ORDER: Role[] = ["buyer", "approver", "requester", "admin"];

export function LoginPage() {
  const { login } = useAuth();
  const demo = useQuery(q.demoAccounts());
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    setBusy(true);
    setError(null);
    try {
      // 画面の切り替えはログイン状態の変化を受けて router が行う（main.tsx）
      await login(loginId, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "ログインできませんでした");
      setBusy(false);
    }
  }

  const accounts = demo.data?.accounts ?? [];
  const groups = ROLE_ORDER.map((r) => ({ role: r, list: accounts.filter((a) => a.role === r) })).filter((g) => g.list.length > 0);

  return (
    <div className="grid min-h-dvh place-items-center bg-frame px-4 py-10">
      <div className="w-full max-w-[420px]">
        <div className="mb-6 flex items-center justify-center gap-2.5">
          <Logo size={30} />
          <span className="text-base font-semibold text-ink">購買稟議アシスタント</span>
        </div>
        <section>
          <div className="rounded-2xl bg-panel p-6 shadow-lift sm:p-8">
            <h1 className="text-lg font-semibold text-ink">ログイン</h1>
            <form onSubmit={submit} className="mt-5 space-y-4" noValidate>
              <label className="block">
                <span className="mb-1.5 block text-xs font-medium text-ink-2">ログイン ID</span>
                <input
                  value={loginId}
                  onChange={(e) => setLoginId(e.target.value)}
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  className="h-10 w-full rounded-lg border border-line-2 bg-panel px-3 text-base text-ink placeholder:text-ink-3 focus:border-ink-3 sm:text-sm"
                  placeholder="例：mizuno"
                />
              </label>
              <label className="block">
                <span className="mb-1.5 block text-xs font-medium text-ink-2">パスワード</span>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  className="h-10 w-full rounded-lg border border-line-2 bg-panel px-3 text-base text-ink focus:border-ink-3 sm:text-sm"
                />
              </label>
              {error && (
                <p role="alert" className="flex gap-2 rounded-lg bg-fail-soft px-3 py-2 text-sm text-fail-ink">
                  <VerdictGlyph verdict="fail" size={14} className="mt-[3px]" />
                  {error}
                </p>
              )}
              <Button type="submit" variant="primary" className="h-10 w-full" disabled={busy || !loginId || !password}>
                {busy ? "ログインしています…" : "ログイン"}
              </Button>
            </form>

            {groups.length > 0 && (
              <div className="mt-8 border-t border-line pt-6">
                <div className="flex items-baseline justify-between gap-3">
                  <h3 className="text-sm font-medium text-ink">デモ用アカウント</h3>
                  {demo.data?.password && (
                    <span className="text-xs text-ink-3">
                      パスワード <code className="font-mono text-ink-2">{demo.data.password}</code>
                    </span>
                  )}
                </div>
                <div className="mt-4 space-y-4">
                  {groups.map((g) => (
                    <div key={g.role}>
                      <div className="mb-1.5 text-2xs font-medium text-ink-3">{ROLE_LABEL[g.role]}</div>
                      <div className="grid grid-cols-2 gap-1.5">
                        {g.list.map((a) => {
                          const selected = loginId === a.login;
                          return (
                            <button
                              key={a.login}
                              type="button"
                              aria-pressed={selected}
                              onClick={() => {
                                setLoginId(a.login);
                                if (demo.data?.password) setPassword(demo.data.password);
                              }}
                              className={cx(
                                "press flex items-center gap-2 rounded-lg border px-2 py-1.5 text-left transition-colors duration-150",
                                selected ? "border-accent bg-accent-soft" : "border-line hover:border-line-2 hover:bg-panel-2",
                              )}
                            >
                              <Avatar name={a.name} size={24} />
                              <span className="min-w-0 flex-1 leading-tight">
                                <span className="block truncate text-xs font-medium text-ink">{a.name}</span>
                                <span className="block truncate text-2xs text-ink-3">{a.title}</span>
                              </span>
                              {selected && <Check className="size-3.5 shrink-0 text-accent" aria-hidden />}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
