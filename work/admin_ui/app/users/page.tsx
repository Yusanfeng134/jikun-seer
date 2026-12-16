import { AppShell } from "@/components/dashboard/app-shell";
import { getOverview, getUsers } from "@/lib/admin-api";
import { usersAction } from "@/app/actions";
import { ConfirmButton } from "@/components/confirm-button";

export const dynamic = "force-dynamic";

export default async function UsersPage() {
  const [u, ov] = await Promise.all([getUsers(), getOverview()]);
  return (
    <AppShell active="users" title="账号权限" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1000px] space-y-4">
        <div className="flex items-end justify-between">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">账号权限</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              登录鉴权：{u.enabled ? "已启用" : "未启用（本地免登录）"}
            </p>
          </div>
          <form action={usersAction}>
            <input type="hidden" name="action" value="toggle" />
            <button className="h-9 rounded-md border bg-background px-3 text-xs font-medium hover:bg-muted">
              {u.enabled ? "关闭登录鉴权" : "启用登录鉴权"}
            </button>
          </form>
        </div>

        <div className="rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">添加后台账号</div>
          <form action={usersAction} className="flex flex-wrap items-end gap-2 p-4">
            <input type="hidden" name="action" value="add" />
            <label className="text-xs text-muted-foreground">
              用户名
              <input
                name="user"
                required
                placeholder="账号名"
                className="mt-1 block h-9 w-40 rounded-md border bg-background px-2 text-sm text-foreground"
              />
            </label>
            <label className="text-xs text-muted-foreground">
              密码
              <input
                name="password"
                type="password"
                required
                placeholder="初始密码"
                className="mt-1 block h-9 w-44 rounded-md border bg-background px-2 text-sm text-foreground"
              />
            </label>
            <label className="text-xs text-muted-foreground">
              角色
              <select
                name="role"
                defaultValue="viewer"
                className="mt-1 block h-9 rounded-md border bg-background px-2 text-sm text-foreground"
              >
                <option value="admin">管理员</option>
                <option value="viewer">只读</option>
              </select>
            </label>
            <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90">
              添加账号
            </button>
          </form>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 font-medium">用户名</th>
                <th className="px-3 py-2.5 font-medium">角色</th>
                <th className="px-3 py-2.5 font-medium">操作</th>
              </tr>
            </thead>
            <tbody>
              {u.users.map((x) => (
                <tr key={x.name} className="border-t">
                  <td className="px-4 py-2.5 font-medium">{x.name}</td>
                  <td className="px-3 py-2.5">
                    <span className="rounded bg-muted px-1.5 py-0.5 text-xs">
                      {x.role === "admin" ? "管理员" : "只读"}
                    </span>
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <form action={usersAction} className="inline-flex items-center gap-1">
                        <input type="hidden" name="action" value="pw" />
                        <input type="hidden" name="user" value={x.name} />
                        <input
                          name="password"
                          type="password"
                          required
                          placeholder="新密码"
                          className="h-7 w-28 rounded-md border bg-background px-2 text-xs"
                        />
                        <button className="h-7 rounded-md border bg-background px-2 text-xs hover:bg-muted">
                          改密
                        </button>
                      </form>
                      <form action={usersAction} className="inline">
                        <input type="hidden" name="action" value="del" />
                        <input type="hidden" name="user" value={x.name} />
                        <ConfirmButton
                          confirmText={`确认删除账号 ${x.name}？`}
                          className="h-7 rounded-md border border-rose-500/40 px-2 text-xs text-rose-600 hover:bg-rose-500/10 dark:text-rose-400"
                        >
                          删除
                        </ConfirmButton>
                      </form>
                    </div>
                  </td>
                </tr>
              ))}
              {u.users.length === 0 && (
                <tr>
                  <td colSpan={3} className="px-4 py-10 text-center text-muted-foreground">
                    未创建后台账号
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </AppShell>
  );
}
