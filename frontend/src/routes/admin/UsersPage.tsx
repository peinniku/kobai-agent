import { useQuery } from "@tanstack/react-query";
import { useCrumbs } from "@/components/shell/crumbs";
import { Avatar } from "@/components/shell/Sidebar";
import { Tag } from "@/components/ui/Badge";
import { PageTitle } from "@/components/ui/Panel";
import { ErrorState, RowsSkeleton } from "@/components/ui/States";
import { ROLE_LABEL, type Role } from "@/lib/auth";
import { formatDateTime } from "@/lib/format";
import { q } from "@/lib/queries";

export function UsersPage() {
  useCrumbs(["管理", "アカウント"], "admin-users");
  const users = useQuery(q.adminUsers());
  return (
    <>
      <PageTitle title="アカウント" />
      <div className="relative overflow-x-auto rounded-xl bg-panel shadow-card">
        {users.isPending ? (
          <RowsSkeleton rows={8} />
        ) : users.isError ? (
          <ErrorState error={users.error} onRetry={() => users.refetch()} />
        ) : (
          <table className="w-full min-w-[760px] text-sm">
            <thead>
              <tr className="text-left text-xs text-ink-3">
                <th className="px-5 py-3 font-medium">氏名</th>
                <th className="px-4 py-3 font-medium">所属</th>
                <th className="px-4 py-3 font-medium">ロール</th>
                <th className="px-4 py-3 font-medium">最後の操作</th>
                <th className="px-5 py-3 text-right font-medium">ログイン中</th>
              </tr>
            </thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.id} className="border-t border-line">
                  <td className="px-5 py-3">
                    <div className="flex items-center gap-3">
                      <Avatar name={u.name} size={30} />
                      <div>
                        <div className="font-medium text-ink">{u.name}</div>
                        <div className="font-mono text-xs text-ink-3">{u.login}</div>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-ink-2">
                    {u.department_name}
                    <div className="text-xs text-ink-3">{u.title}</div>
                  </td>
                  <td className="px-4 py-3">
                    <Tag>
                      {ROLE_LABEL[u.role as Role]}
                      {u.tier && `・${u.tier}`}
                    </Tag>
                  </td>
                  <td className="num px-4 py-3 text-ink-2">{u.last_seen_at ? formatDateTime(u.last_seen_at) : "—"}</td>
                  <td className="num px-5 py-3 text-right text-ink-2">{u.active_sessions ? `${u.active_sessions} セッション` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
