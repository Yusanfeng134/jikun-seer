import { AppShell } from "@/components/dashboard/app-shell";
import { getBatches, getOverview } from "@/lib/admin-api";
import { batchAction } from "@/app/actions";
import { ConfirmButton } from "@/components/confirm-button";

export const dynamic = "force-dynamic";

export default async function BatchPage() {
  const [b, ov] = await Promise.all([getBatches(), getOverview()]);
  return (
    <AppShell active="batch" title="测试批次" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1400px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">测试批次</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            共 {b.items.length} 个批次
          </p>
        </div>
        <div className="rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">创建测试批次</div>
          <form
            action={batchAction}
            className="grid grid-cols-1 gap-2 p-4 sm:grid-cols-3 lg:grid-cols-6"
          >
            <input type="hidden" name="action" value="add" />
            {[
              ["name", "批次名称"],
              ["version", "版本号"],
              ["goal", "目标局数"],
              ["started", "开始时间"],
              ["pass", "通过局数"],
              ["note", "备注"],
            ].map(([k, label]) => (
              <label key={k} className="text-xs text-muted-foreground">
                {label}
                <input
                  name={k}
                  className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm"
                />
              </label>
            ))}
            <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground sm:col-span-3 lg:col-span-6">
              创建批次
            </button>
          </form>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">ID</th>
                  <th className="px-3 py-2.5 font-medium">批次</th>
                  <th className="px-3 py-2.5 font-medium">版本</th>
                  <th className="px-3 py-2.5 font-medium">开始</th>
                  <th className="px-3 py-2.5 font-medium">状态</th>
                  <th className="px-3 py-2.5 font-medium">目标/通过</th>
                  <th className="px-3 py-2.5 font-medium">备注</th>
                  <th className="px-3 py-2.5 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {b.items.map((it) => (
                  <tr key={it.id} className="border-t">
                    <td className="px-4 py-2.5 text-xs text-muted-foreground">{it.id}</td>
                    <td className="px-3 py-2.5 font-medium">{it.name}</td>
                    <td className="px-3 py-2.5">v{it.version}</td>
                    <td className="px-3 py-2.5 text-xs text-muted-foreground">
                      {it.started || "-"}
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={
                          "rounded px-1.5 py-0.5 text-xs " +
                          (it.status === "closed"
                            ? "bg-muted text-muted-foreground"
                            : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400")
                        }
                      >
                        {it.status === "closed" ? "已关闭" : "进行中"}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-xs">
                      {it.goal || "-"} / {it.pass || "-"}
                    </td>
                    <td className="max-w-[320px] truncate px-3 py-2.5 text-xs text-muted-foreground">
                      {it.note || "-"}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5">
                      <form action={batchAction} className="inline">
                        <input type="hidden" name="action" value="close" />
                        <input type="hidden" name="id" value={it.id} />
                        <button className="h-7 rounded-md border bg-background px-2 text-xs hover:bg-muted">
                          {it.status === "closed" ? "重新打开" : "关闭"}
                        </button>
                      </form>
                      <form action={batchAction} className="inline">
                        <input type="hidden" name="action" value="delete" />
                        <input type="hidden" name="id" value={it.id} />
                        <ConfirmButton
                          confirmText="确认删除该测试批次？"
                          className="ml-1 h-7 rounded-md border border-rose-500/40 px-2 text-xs text-rose-600 hover:bg-rose-500/10 dark:text-rose-400"
                        >
                          删除
                        </ConfirmButton>
                      </form>
                    </td>
                  </tr>
                ))}
                {b.items.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-4 py-12 text-center text-muted-foreground">
                      暂无测试批次，可在上方表单创建
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
