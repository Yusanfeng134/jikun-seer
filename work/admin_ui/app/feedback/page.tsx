import { AppShell } from "@/components/dashboard/app-shell";
import { getFeedback, getOverview } from "@/lib/admin-api";
import { feedbackAction } from "@/app/actions";
import { ConfirmButton } from "@/components/confirm-button";

export const dynamic = "force-dynamic";

const statusLabel: Record<string, string> = {
  open: "待处理",
  fixed: "已修复",
  ignored: "已忽略",
};

export default async function FeedbackPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const stRaw = sp.status;
  const status = (Array.isArray(stRaw) ? stRaw[0] : stRaw) || "";
  const [fb, ov] = await Promise.all([getFeedback(status), getOverview()]);
  return (
    <AppShell active="feedback" title="反馈登记" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">反馈登记</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            共 {fb.total} 条反馈
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3">
          {[
            ["", "全部"],
            ["open", "待处理"],
            ["fixed", "已修复"],
            ["ignored", "已忽略"],
          ].map(([v, label]) => (
            <a
              key={v}
              href={v ? `/feedback?status=${v}` : "/feedback"}
              className={
                "inline-flex h-8 items-center rounded-md border px-3 text-xs font-medium " +
                (status === v
                  ? "bg-primary text-primary-foreground"
                  : "bg-background hover:bg-muted")
              }
            >
              {label}
            </a>
          ))}
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2.5 font-medium">ID</th>
                  <th className="px-3 py-2.5 font-medium">时间</th>
                  <th className="px-3 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 font-medium">版本</th>
                  <th className="px-3 py-2.5 font-medium">分类</th>
                  <th className="px-3 py-2.5 font-medium">内容</th>
                  <th className="px-3 py-2.5 font-medium">状态</th>
                  <th className="px-3 py-2.5 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {fb.items.map((it) => (
                  <tr key={it.id} className="border-t">
                    <td className="px-3 py-2.5 text-xs text-muted-foreground">{it.id}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground">
                      {it.ts}
                    </td>
                    <td className="px-3 py-2.5 text-primary">
                      {it.uid ? (
                        <a href={`/accounts/${it.uid}`} className="hover:underline">
                          {it.uid}
                        </a>
                      ) : (
                        "-"
                      )}
                    </td>
                    <td className="px-3 py-2.5">{it.version}</td>
                    <td className="px-3 py-2.5 text-xs">
                      {it.category}
                      {it.source === "客户端" ? "·客户端" : ""}
                    </td>
                    <td className="max-w-[520px] px-3 py-2.5 text-xs">{it.content}</td>
                    <td className="whitespace-nowrap px-3 py-2.5">
                      <span
                        className={
                          "rounded px-1.5 py-0.5 text-xs " +
                          (it.status === "open"
                            ? "bg-amber-500/10 text-amber-600 dark:text-amber-400"
                            : it.status === "fixed"
                              ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                              : "bg-muted text-muted-foreground")
                        }
                      >
                        {statusLabel[it.status] || it.status}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5">
                      <form action={feedbackAction} className="flex gap-1">
                        <input type="hidden" name="id" value={it.id} />
                        <button
                          name="do"
                          value="status"
                          className="h-7 rounded-md border bg-background px-2 text-xs hover:bg-muted"
                        >
                          {it.status === "fixed" ? "标为待处理" : "标为已修复"}
                        </button>
                      </form>
                      <form action={feedbackAction}>
                        <input type="hidden" name="id" value={it.id} />
                        <ConfirmButton
                          name="do"
                          value="delete"
                          confirmText="确认删除这条反馈？"
                          className="mt-1 h-7 rounded-md border border-rose-500/40 px-2 text-xs text-rose-600 hover:bg-rose-500/10 dark:text-rose-400"
                        >
                          删除
                        </ConfirmButton>
                      </form>
                    </td>
                  </tr>
                ))}
                {fb.items.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-4 py-12 text-center text-muted-foreground">
                      暂无反馈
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
