import { AppShell } from "@/components/dashboard/app-shell";
import { StatsCards } from "@/components/dashboard/stats-cards";
import { OverviewCharts } from "@/components/dashboard/overview-charts";
import { getOverview } from "@/lib/admin-api";

export const dynamic = "force-dynamic";

export default async function MetricsPage() {
  const ov = await getOverview();
  return (
    <AppShell active="metrics" title="数据指标" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1600px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">数据指标</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            全部账号与对局汇总 · 最近同步 {ov.last_sync}
          </p>
        </div>
        <StatsCards stats={ov.stats} />
        <OverviewCharts daily={ov.daily} />

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-4 py-3">
              <h3 className="text-sm font-medium">版本分布</h3>
            </div>
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">版本</th>
                  <th className="px-3 py-2.5 text-right font-medium">账号</th>
                  <th className="px-3 py-2.5 text-right font-medium">对局</th>
                  <th className="px-3 py-2.5 text-right font-medium">胜率</th>
                </tr>
              </thead>
              <tbody>
                {ov.versions.map((v) => (
                  <tr key={v.version} className="border-t">
                    <td className="px-4 py-2.5 font-medium">v{v.version}</td>
                    <td className="px-3 py-2.5 text-right">{v.accounts}</td>
                    <td className="px-3 py-2.5 text-right">{v.games}</td>
                    <td className="px-3 py-2.5 text-right">{v.winrate}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-4 py-3">
              <h3 className="text-sm font-medium">每日明细</h3>
            </div>
            <div className="max-h-[360px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">日期</th>
                    <th className="px-3 py-2.5 text-right font-medium">对局</th>
                    <th className="px-3 py-2.5 text-right font-medium">胜</th>
                    <th className="px-3 py-2.5 text-right font-medium">异常</th>
                    <th className="px-3 py-2.5 text-right font-medium">胜率</th>
                  </tr>
                </thead>
                <tbody>
                  {[...ov.daily].reverse().map((d) => (
                    <tr key={d.date} className="border-t">
                      <td className="px-4 py-2.5">{d.date}</td>
                      <td className="px-3 py-2.5 text-right">{d.games}</td>
                      <td className="px-3 py-2.5 text-right">{d.wins}</td>
                      <td className="px-3 py-2.5 text-right">{d.abnormal}</td>
                      <td className="px-3 py-2.5 text-right">{d.winrate}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
