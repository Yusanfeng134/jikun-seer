import { AppShell } from "@/components/dashboard/app-shell";
import { getOverview, getVersions } from "@/lib/admin-api";

export const dynamic = "force-dynamic";

export default async function VersionsPage() {
  const [v, ov] = await Promise.all([getVersions(), getOverview()]);
  const max = Math.max(...v.rows.map((r) => r.games), 1);
  return (
    <AppShell active="versions" title="版本对比" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1400px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">版本对比</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            按客户端上传 meta.json 的版本统计
          </p>
        </div>
        <div className="overflow-hidden rounded-xl border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 font-medium">版本</th>
                <th className="px-3 py-2.5 text-right font-medium">对局</th>
                <th className="px-3 py-2.5 text-right font-medium">胜</th>
                <th className="px-3 py-2.5 text-right font-medium">负</th>
                <th className="px-3 py-2.5 text-right font-medium">胜率</th>
                <th className="px-3 py-2.5 text-right font-medium">平均回合</th>
                <th className="px-3 py-2.5 text-right font-medium">平均耗时</th>
                <th className="px-4 py-2.5 font-medium">占比</th>
              </tr>
            </thead>
            <tbody>
              {v.rows.map((r) => (
                <tr key={r.version} className="border-t">
                  <td className="px-4 py-2.5 font-medium">v{r.version}</td>
                  <td className="px-3 py-2.5 text-right">{r.games}</td>
                  <td className="px-3 py-2.5 text-right text-emerald-600 dark:text-emerald-400">
                    {r.wins}
                  </td>
                  <td className="px-3 py-2.5 text-right text-rose-600 dark:text-rose-400">
                    {r.losses}
                  </td>
                  <td className="px-3 py-2.5 text-right">{r.winrate}%</td>
                  <td className="px-3 py-2.5 text-right">{r.avg_rounds}</td>
                  <td className="px-3 py-2.5 text-right">{r.avg_dur}s</td>
                  <td className="px-4 py-2.5">
                    <div className="h-1.5 w-32 overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full rounded-full bg-primary"
                        style={{ width: `${(r.games / max) * 100}%` }}
                      />
                    </div>
                  </td>
                </tr>
              ))}
              {v.rows.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-muted-foreground">
                    暂无版本数据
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
