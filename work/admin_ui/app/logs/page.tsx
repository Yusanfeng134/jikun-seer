import { AppShell } from "@/components/dashboard/app-shell";
import { getLogs, getOverview } from "@/lib/admin-api";
import { deleteLogAction } from "@/app/actions";
import { ConfirmButton } from "@/components/confirm-button";
import { Search, Download } from "lucide-react";

export const dynamic = "force-dynamic";

export default async function LogsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const qRaw = sp.q;
  const q = (Array.isArray(qRaw) ? qRaw[0] : qRaw) || "";
  const [logs, ov] = await Promise.all([getLogs(q), getOverview()]);
  return (
    <AppShell active="logs" title="日志文件" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1600px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">日志文件</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            共 {logs.total} 个日志包，当前显示 {logs.shown} 个
          </p>
        </div>
        <form
          method="get"
          action="/logs"
          className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3"
        >
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              name="q"
              defaultValue={q}
              placeholder="文件名 / UID / 版本"
              className="h-9 w-64 rounded-md border bg-background pl-8 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring"
            />
          </div>
          <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground">
            筛选
          </button>
          <a
            href="/logs"
            className="inline-flex h-9 items-center rounded-md border bg-background px-3 text-sm hover:bg-muted"
          >
            重置
          </a>
        </form>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">文件</th>
                  <th className="px-3 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 text-right font-medium">对局</th>
                  <th className="px-3 py-2.5 text-right font-medium">胜</th>
                  <th className="px-3 py-2.5 text-right font-medium">胜率</th>
                  <th className="px-3 py-2.5 font-medium">版本</th>
                  <th className="px-3 py-2.5 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {logs.rows.map((f) => (
                  <tr key={f.name} className="border-t hover:bg-muted/30">
                    <td className="max-w-[360px] truncate px-4 py-2.5 font-mono text-xs">
                      {f.name}
                    </td>
                    <td className="px-3 py-2.5 text-primary">
                      {f.uid ? (
                        <a href={`/accounts/${f.uid}`} className="hover:underline">
                          {f.uid}
                        </a>
                      ) : (
                        "-"
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-right">{f.games}</td>
                    <td className="px-3 py-2.5 text-right">{f.wins}</td>
                    <td className="px-3 py-2.5 text-right">
                      {f.games ? Math.round((f.wins / f.games) * 100) : 0}%
                    </td>
                    <td className="px-3 py-2.5">{f.version}</td>
                    <td className="px-3 py-2.5 text-right">
                      <a
                        href={`http://127.0.0.1:8765/dl?f=${encodeURIComponent(f.name)}`}
                        className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                      >
                        <Download className="size-3" /> 下载
                      </a>
                      <form action={deleteLogAction} className="inline">
                        <input type="hidden" name="f" value={f.name} />
                        <ConfirmButton
                          confirmText="删除本地日志包？"
                          className="ml-2 text-xs text-rose-600 hover:underline dark:text-rose-400"
                        >
                          删本地
                        </ConfirmButton>
                      </form>
                      <form action={deleteLogAction} className="inline">
                        <input type="hidden" name="f" value={f.name} />
                        <input type="hidden" name="remote" value="1" />
                        <ConfirmButton
                          confirmText="同时删除 OSS 远端对象？不可恢复！"
                          className="ml-2 text-xs text-rose-600 hover:underline dark:text-rose-400"
                        >
                          删远端
                        </ConfirmButton>
                      </form>
                    </td>
                  </tr>
                ))}
                {logs.rows.length === 0 && (
                  <tr>
                    <td colSpan={7} className="px-4 py-12 text-center text-muted-foreground">
                      没有匹配的日志包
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
