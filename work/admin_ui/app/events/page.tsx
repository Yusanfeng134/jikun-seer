import { AppShell } from "@/components/dashboard/app-shell";
import { getEvents, getOverview } from "@/lib/admin-api";
import { Search } from "lucide-react";

export const dynamic = "force-dynamic";

export default async function EventsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const qRaw = sp.q;
  const q = (Array.isArray(qRaw) ? qRaw[0] : qRaw) || "";
  const [ev, ov] = await Promise.all([getEvents(q), getOverview()]);
  return (
    <AppShell active="events" title="异常" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">异常事件</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            共 {ev.total} 条事件，当前显示 {ev.rows.length} 条
          </p>
        </div>
        <form
          method="get"
          action="/events"
          className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3"
        >
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              name="q"
              defaultValue={q}
              placeholder="搜索事件内容"
              className="h-9 w-64 rounded-md border bg-background pl-8 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring"
            />
          </div>
          <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground">
            筛选
          </button>
          <a
            href="/events"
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
                  <th className="px-4 py-2.5 font-medium">时间</th>
                  <th className="px-3 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 font-medium">类型</th>
                  <th className="px-3 py-2.5 font-medium">内容</th>
                </tr>
              </thead>
              <tbody>
                {ev.rows.map((e, i) => (
                  <tr key={i} className="border-t">
                    <td className="whitespace-nowrap px-4 py-2.5 text-xs text-muted-foreground">
                      {e.ts}
                    </td>
                    <td className="px-3 py-2.5 text-primary">
                      {e.uid ? (
                        <a href={`/accounts/${e.uid}`} className="hover:underline">
                          {e.uid}
                        </a>
                      ) : (
                        "-"
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-xs">{e.type}</td>
                    <td className="px-3 py-2.5 text-xs">{e.line}</td>
                  </tr>
                ))}
                {ev.rows.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-4 py-12 text-center text-muted-foreground">
                      没有匹配的异常事件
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
