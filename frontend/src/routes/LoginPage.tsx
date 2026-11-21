import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ChevronDown, LoaderCircle } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Avatar } from "@/components/shell/Sidebar";
import { Button } from "@/components/ui/Button";
import { Logo } from "@/components/ui/Logo";
import { VerdictGlyph } from "@/components/ui/Verdict";
import { ROLE_LABEL, type Role, useAuth } from "@/lib/auth";
import { cx } from "@/lib/cx";
import { q } from "@/lib/queries";

const ROLE_ORDER: Role[] = ["buyer", "approver", "requester", "admin"];
// デモの入口：役割ごとに 1 人。押すとその人の画面から始まる
const FEATURED = ["mizuno", "ishida", "harada", "mori"];
const ROLE_JOB: Record<Role, string> = {
  buyer: "見積を依頼して比べ、申請書を書いて出す",
  approver: "届いた申請を確かめて、承認か差し戻し。スマホでも",
  requester: "自分の部署の依頼が、いまどこにあるか",
  admin: "誰がいつ何をしたかの記録、システムの状態、マスタ",
};
const STAGES = [
  { label: "見積依頼", text: "規程で絞った仕入先にメールで依頼。返信の見積は自動で読み取る" },
  { label: "比較・選定", text: "送料や保証を含めた総額と規程で比べ、推薦を 1 社" },
  { label: "申請書", text: "エージェントが事実の一覧だけを使って書き、数字はすべて照合" },
  { label: "決裁", text: "金額で決まる決裁者が、スマホで承認・差し戻し" },
];
const PROOF = [
  { figure: "0", unit: "件", text: "見積 100 通を読んで、気づけない誤り" },
  { figure: "9/9", unit: "", text: "過去の失敗を、発注の前に検出" },
  { figure: "全数", unit: "", text: "申請書の数字を、事実と照合" },
];

type Account = { login: string; name: string; title: string; role: Role };

export function LoginPage() {
  const { login } = useAuth();
  const demo = useQuery(q.demoAccounts());
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null); // ログイン中のアカウント（フォームは "form"）
  const [showForm, setShowForm] = useState(false);
  const [showAll, setShowAll] = useState(false);

  async function enter(id: string, pw: string, who: string) {
    setBusy(who);
    setError(null);
    try {
      // 画面の切り替えはログイン状態の変化を受けて router が行う（main.tsx）
      await login(id, pw);
    } catch (err) {
      setError(err instanceof Error ? err.message : "ログインできませんでした");
      setBusy(null);
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void enter(loginId, password, "form");
  };

  const accounts = (demo.data?.accounts ?? []) as Account[];
  const pw = demo.data?.password ?? null;
  const featured = ROLE_ORDER.map(
    (r) => accounts.find((a) => a.role === r && FEATURED.includes(a.login)) ?? accounts.find((a) => a.role === r),
  ).filter((a): a is Account => Boolean(a));
  const others = accounts.filter((a) => !featured.includes(a));
  const hasDemo = Boolean(pw && featured.length);

  const form = (
    <form onSubmit={submit} className="space-y-3.5" noValidate>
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
      <Button type="submit" variant={hasDemo ? "secondary" : "primary"} className="h-10 w-full" disabled={Boolean(busy) || !loginId || !password}>
        {busy === "form" ? "ログインしています…" : "ログイン"}
      </Button>
    </form>
  );

  return (
    <div className="min-h-dvh bg-frame">
      <div className="mx-auto grid min-h-dvh max-w-[1180px] items-center gap-10 px-4 py-10 sm:px-8 lg:grid-cols-[minmax(0,1fr)_440px] lg:gap-16 lg:py-14">
        {/* 何の道具か：段階と、評価で確かめた数字 */}
        <section className="login-in max-w-[560px]">
          <div className="flex items-center gap-2.5">
            <Logo size={30} />
            <span className="text-base font-semibold text-ink">購買稟議アシスタント</span>
          </div>
          <h1 className="mt-8 text-[28px] leading-[1.35] font-semibold tracking-[-0.015em] text-ink sm:text-[32px]">
            見積の比較から、
            <br />
            購買申請と決裁まで。
          </h1>
          <p className="mt-4 text-[15px] leading-7 text-pretty text-ink-2">
            AI が見積を読み、申請書を書く。プログラムが総額と購買規程を確かめて推薦する。決めて承認するのは人。
            <span className="block text-sm text-ink-3">架空の会社「朝凪精密工業」の調達部を舞台にしたデモです。</span>
          </p>

          <ol className="mt-8 hidden space-y-0 sm:block">
            {STAGES.map((s, i) => (
              <li key={s.label} className="grid grid-cols-[1.75rem_minmax(0,1fr)] gap-3">
                <span className="relative flex justify-center">
                  <span className="z-[1] mt-0.5 grid size-5 place-items-center rounded-full bg-accent text-2xs font-semibold text-on-accent">{i + 1}</span>
                  {i < STAGES.length - 1 && <span aria-hidden className="absolute top-6 bottom-0 w-px bg-accent-line" />}
                </span>
                <div className="pb-4">
                  <div className="text-sm font-semibold text-ink">{s.label}</div>
                  <div className="text-sm leading-6 text-ink-2">{s.text}</div>
                </div>
              </li>
            ))}
          </ol>

          <dl className="mt-6 hidden grid-cols-3 gap-3 sm:grid">
            {PROOF.map((p) => (
              <div key={p.text} className="rounded-xl bg-panel/70 px-4 py-3.5 ring-1 ring-line">
                <dt className="sr-only">{p.text}</dt>
                <dd className="num text-2xl font-semibold tracking-[-0.01em] text-ink">
                  {p.figure}
                  <span className="ml-0.5 text-sm font-medium text-ink-2">{p.unit}</span>
                </dd>
                <dd className="mt-1 text-xs leading-5 text-pretty text-ink-2 [word-break:auto-phrase]">{p.text}</dd>
              </div>
            ))}
          </dl>
        </section>

        {/* 入口 */}
        <section aria-label="ログイン" className="login-in w-full [animation-delay:80ms]">
          <div className="rounded-2xl bg-panel p-5 shadow-lift sm:p-7">
            {hasDemo ? (
              <>
                <h2 className="text-lg font-semibold text-ink">デモで試す</h2>
                <p className="mt-1 text-sm text-ink-2">役割を選ぶと、その人の画面から始まります。</p>
                <ul className="mt-5 space-y-2">
                  {featured.map((a) => (
                    <li key={a.login}>
                      <button
                        type="button"
                        disabled={Boolean(busy)}
                        onClick={() => void enter(a.login, pw!, a.login)}
                        className={cx(
                          "group press flex w-full items-center gap-3 rounded-xl px-3.5 py-3 text-left ring-1 transition-[background-color,box-shadow] duration-150 disabled:cursor-default",
                          a.role === "buyer" ? "bg-accent-soft ring-accent-line hover:ring-accent" : "ring-line hover:bg-panel-2 hover:ring-line-2",
                          busy && busy !== a.login && "opacity-60",
                        )}
                      >
                        <Avatar name={a.name} size={36} />
                        <span className="min-w-0 flex-1">
                          <span className="flex items-baseline gap-2">
                            <span className="text-sm font-semibold text-ink">{ROLE_LABEL[a.role]}</span>
                            <span className="truncate text-xs text-ink-3">
                              {a.name}・{a.title}
                            </span>
                          </span>
                          <span className="mt-0.5 block text-xs leading-5 text-ink-2">{ROLE_JOB[a.role]}</span>
                        </span>
                        {busy === a.login ? (
                          <LoaderCircle className="size-4 shrink-0 animate-spin text-accent" aria-label="ログインしています" />
                        ) : (
                          <ArrowRight className="size-4 shrink-0 text-ink-3 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-ink" aria-hidden />
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
                <p className="mt-3 text-xs text-ink-3">はじめてなら購買担当から。依頼から推薦・申請書までを 1 画面で進めます。</p>

                {others.length > 0 && (
                  <Disclosure open={showAll} onToggle={() => setShowAll((o) => !o)} label={`ほかのアカウント（${others.length}）`}>
                    <div className="grid grid-cols-2 gap-1.5 pt-2">
                      {others.map((a) => (
                        <button
                          key={a.login}
                          type="button"
                          disabled={Boolean(busy)}
                          onClick={() => void enter(a.login, pw!, a.login)}
                          className="press flex items-center gap-2 rounded-lg px-2 py-1.5 text-left ring-1 ring-line transition-colors duration-150 hover:bg-panel-2"
                        >
                          <Avatar name={a.name} size={24} />
                          <span className="min-w-0 flex-1 leading-tight">
                            <span className="block truncate text-xs font-medium text-ink">{a.name}</span>
                            <span className="block truncate text-2xs text-ink-3">
                              {ROLE_LABEL[a.role]}・{a.title}
                            </span>
                          </span>
                          {busy === a.login && <LoaderCircle className="size-3.5 shrink-0 animate-spin text-accent" aria-hidden />}
                        </button>
                      ))}
                    </div>
                  </Disclosure>
                )}
                <Disclosure open={showForm} onToggle={() => setShowForm((o) => !o)} label="ID とパスワードでログイン">
                  <div className="pt-2">
                    {form}
                    <p className="mt-2 text-xs text-ink-3">
                      デモのパスワードは <code className="font-mono text-ink-2">{pw}</code>（全員共通）
                    </p>
                  </div>
                </Disclosure>
              </>
            ) : (
              <>
                <h2 className="mb-5 text-lg font-semibold text-ink">ログイン</h2>
                {form}
              </>
            )}
            {error && (
              <p role="alert" className="mt-4 flex gap-2 rounded-lg bg-fail-soft px-3 py-2 text-sm text-fail-ink">
                <VerdictGlyph verdict="fail" size={14} className="mt-[3px]" />
                {error}
              </p>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

/** 開閉する区画。高さ 0 から中身の高さへ開く */
function Disclosure({ open, onToggle, label, children }: { open: boolean; onToggle: () => void; label: string; children: React.ReactNode }) {
  return (
    <div className="mt-4 border-t border-line pt-3">
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full items-center gap-2 py-1 text-left text-sm font-medium text-ink-2 hover:text-ink">
        {label}
        <ChevronDown className={cx("ml-auto size-4 text-ink-3 transition-transform duration-200", open && "rotate-180")} aria-hidden />
      </button>
      <div className={cx("grid transition-[grid-template-rows] duration-300 ease-[var(--ease-out)]", open ? "grid-rows-[1fr]" : "grid-rows-[0fr]")} inert={!open}>
        <div className="min-h-0 overflow-hidden">{children}</div>
      </div>
    </div>
  );
}
