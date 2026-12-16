import { AppShell } from "@/components/dashboard/app-shell";
import { getAI, getOverview } from "@/lib/admin-api";

export const dynamic = "force-dynamic";

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <div className="border-b px-4 py-3 text-sm font-medium">{title}</div>
      {children}
    </div>
  );
}

function KV({ items }: { items: [string, string | number][] }) {
  return (
    <div className="grid grid-cols-2 gap-3 p-4 sm:grid-cols-4">
      {items.map(([k, v]) => (
        <div key={k}>
          <div className="text-xs text-muted-foreground">{k}</div>
          <div className="mt-1 text-lg font-semibold">{v}</div>
        </div>
      ))}
    </div>
  );
}

export default async function AIPage() {
  const [ai, ov] = await Promise.all([getAI(), getOverview()]);
  const speedTotal =
    (ai.speed.faster || 0) + (ai.speed.slower || 0) + (ai.speed.unknown || 0) || 1;
  const pct = (n?: number) => `${Math.round((100 * (n || 0)) / speedTotal)}%`;
  return (
    <AppShell active="ai" title="AI 决策" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">AI 决策遥测</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {ai.total} 局遥测 · {ai.accounts} 个账号 · 更新于 {ai.updated || "-"}
          </p>
        </div>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card title="总体">
            <KV
              items={[
                ["胜率", `${ai.winrate}%`],
                ["平均回合", ai.avg_rounds],
                ["平均耗时", `${ai.avg_dur}s`],
                ["AI 换人建议", ai.switch_signal],
                ["异常收尾", ai.anomaly_total],
              ]}
            />
          </Card>
          <Card title="速度线判定">
            <KV
              items={[
                ["先手", `${ai.speed.faster || 0}（${pct(ai.speed.faster)}）`],
                ["后手", `${ai.speed.slower || 0}（${pct(ai.speed.slower)}）`],
                ["不确定", `${ai.speed.unknown || 0}（${pct(ai.speed.unknown)}）`],
                ["合计", speedTotal],
              ]}
            />
          </Card>
        </div>
        <Card title="联防 / 换手 AI">
          <KV
            items={[
              ["评估次数", ai.switch.eval],
              ["建议换人", ai.switch.signal],
              ["执行", ai.switch.applied],
              ["建议率", `${ai.switch.signal_rate}%`],
              ["执行率", `${ai.switch.apply_rate}%`],
              ["有建议胜率", `${ai.switch.sig_winrate}%（${ai.switch.sig_n} 局）`],
              ["无建议胜率", `${ai.switch.nosig_winrate}%（${ai.switch.nosig_n} 局）`],
              ["有效出招回合", ai.switch.skill_rounds],
            ]}
          />
        </Card>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card title="异常 / 风控类型">
            <div className="divide-y text-sm">
              {[...Object.entries(ai.anomaly), ...Object.entries(ai.risk).map(
                ([k, v]) => [`风险:${k}`, v] as [string, number]
              )].map(([k, v]) => (
                <div key={k} className="flex items-center justify-between px-4 py-2">
                  <span className="text-muted-foreground">{k}</span>
                  <span className="font-medium">{v}</span>
                </div>
              ))}
              <div className="px-4 py-2 text-xs text-muted-foreground">
                含异常对局胜率 {ai.anomaly_winrate}%（{ai.anomaly_n} 局）；无异常{" "}
                {ai.noanomaly_winrate}%（{ai.noanomaly_n} 局）
              </div>
            </div>
          </Card>
          <Card title="按账号">
            <div className="max-h-[360px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">UID</th>
                    <th className="px-3 py-2 font-medium">版本</th>
                    <th className="px-3 py-2 text-right font-medium">对局</th>
                    <th className="px-3 py-2 text-right font-medium">胜率</th>
                    <th className="px-3 py-2 text-right font-medium">先/后</th>
                    <th className="px-3 py-2 text-right font-medium">建议</th>
                  </tr>
                </thead>
                <tbody>
                  {ai.by_uid.map((u) => (
                    <tr key={u.uid} className="border-t">
                      <td className="px-3 py-2 text-primary">{u.uid}</td>
                      <td className="px-3 py-2 text-xs text-muted-foreground">
                        {u.versions.join(",")}
                      </td>
                      <td className="px-3 py-2 text-right">{u.battles}</td>
                      <td className="px-3 py-2 text-right">{u.winrate}%</td>
                      <td className="px-3 py-2 text-right text-xs">
                        {u.faster_pct}% / {u.slower_pct}%
                      </td>
                      <td className="px-3 py-2 text-right">{u.signals}</td>
                    </tr>
                  ))}
                  {ai.by_uid.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-3 py-8 text-center text-muted-foreground">
                        暂无遥测数据
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </div>

        <Card title="最近遥测（20 局）">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">时间</th>
                  <th className="px-3 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 font-medium">版本</th>
                  <th className="px-3 py-2.5 font-medium">模式</th>
                  <th className="px-3 py-2.5 font-medium">结果</th>
                  <th className="px-3 py-2.5 text-right font-medium">回合</th>
                  <th className="px-3 py-2.5 text-right font-medium">先/后</th>
                  <th className="px-3 py-2.5 text-right font-medium">换人建议</th>
                </tr>
              </thead>
              <tbody>
                {ai.latest.map((e, i) => (
                  <tr key={i} className="border-t">
                    <td className="px-4 py-2.5 text-xs text-muted-foreground">{e.ts}</td>
                    <td className="px-3 py-2.5 text-primary">{e.uid}</td>
                    <td className="px-3 py-2.5">{e.version}</td>
                    <td className="px-3 py-2.5">{e.mode}</td>
                    <td className="px-3 py-2.5">{e.won ? "胜" : "负"}</td>
                    <td className="px-3 py-2.5 text-right">{e.rounds}</td>
                    <td className="px-3 py-2.5 text-right text-xs">
                      {e.faster}/{e.slower}
                    </td>
                    <td className="px-3 py-2.5 text-right">{e.signals}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <p className="text-xs text-muted-foreground">
          离线评估报告见 work/offline_ai_eval_report.md；遥测随日志包上传（v1.5.0+）。
        </p>
      </div>
    </AppShell>
  );
}
