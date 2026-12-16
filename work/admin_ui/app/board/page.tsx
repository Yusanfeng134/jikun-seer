import { AppShell } from "@/components/dashboard/app-shell";
import { getBoard, getOverview } from "@/lib/admin-api";

export const dynamic = "force-dynamic";

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <div className="border-b px-4 py-3 text-sm font-medium">{title}</div>
      {children}
    </div>
  );
}

export default async function BoardPage() {
  const [b, ov] = await Promise.all([getBoard(), getOverview()]);
  return (
    <AppShell active="board" title="测试看板" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1600px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">测试看板</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            最新日志包：{b.latest_upload || "-"} · 最近同步：{b.last_sync}
          </p>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {[
            ["日志包", b.files],
            ["账号", b.accounts],
            ["24h 活跃", b.active24],
            ["零对局账号", b.zero_games],
            ["对局总数", b.games],
          ].map(([k, v]) => (
            <div key={String(k)} className="rounded-xl border bg-card p-4">
              <div className="text-xs text-muted-foreground">{k}</div>
              <div className="mt-1 text-2xl font-semibold">{v}</div>
            </div>
          ))}
        </div>

        <Card title="版本分布">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 font-medium">版本</th>
                <th className="px-3 py-2.5 text-right font-medium">账号</th>
                <th className="px-3 py-2.5 text-right font-medium">对局</th>
                <th className="px-3 py-2.5 text-right font-medium">胜</th>
                <th className="px-3 py-2.5 text-right font-medium">胜率</th>
                <th className="px-3 py-2.5 text-right font-medium">异常</th>
              </tr>
            </thead>
            <tbody>
              {b.versions.map((v) => (
                <tr key={v.version} className="border-t">
                  <td className="px-4 py-2.5 font-medium">v{v.version}</td>
                  <td className="px-3 py-2.5 text-right">{v.accounts}</td>
                  <td className="px-3 py-2.5 text-right">{v.games}</td>
                  <td className="px-3 py-2.5 text-right">{v.wins}</td>
                  <td className="px-3 py-2.5 text-right">{v.winrate}%</td>
                  <td className="px-3 py-2.5 text-right">{v.abnormal}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Card title="账号测试状态（按最近活跃，最多 30）">
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">UID</th>
                    <th className="px-3 py-2 font-medium">版本</th>
                    <th className="px-3 py-2 text-right font-medium">对局</th>
                    <th className="px-3 py-2 text-right font-medium">胜率</th>
                    <th className="px-3 py-2 text-right font-medium">异常</th>
                    <th className="px-3 py-2 text-right font-medium">最近</th>
                  </tr>
                </thead>
                <tbody>
                  {b.accounts_rows.map((a) => (
                    <tr key={a.uid} className="border-t">
                      <td className="px-3 py-2 text-primary">
                        <a href={`/accounts/${a.uid}`} className="hover:underline">
                          {a.uid}
                        </a>
                      </td>
                      <td className="px-3 py-2">{a.version}</td>
                      <td className="px-3 py-2 text-right">{a.games}</td>
                      <td className="px-3 py-2 text-right">{a.winrate}%</td>
                      <td className="px-3 py-2 text-right">{a.abnormal}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right text-xs text-muted-foreground">
                        {a.last}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="最近对局">
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">时间</th>
                    <th className="px-3 py-2 font-medium">UID</th>
                    <th className="px-3 py-2 font-medium">模式</th>
                    <th className="px-3 py-2 text-right font-medium">回合</th>
                    <th className="px-3 py-2 text-right font-medium">结果</th>
                  </tr>
                </thead>
                <tbody>
                  {b.recent.map((r, i) => (
                    <tr key={i} className="border-t">
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-muted-foreground">
                        {r.ts}
                      </td>
                      <td className="px-3 py-2 text-primary">{r.uid}</td>
                      <td className="px-3 py-2">{r.mode}</td>
                      <td className="px-3 py-2 text-right">{r.rounds}</td>
                      <td className="px-3 py-2 text-right">
                        {r.won ? "胜" : "负"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>

        <Card title="最新日志包（最多 12）">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 font-medium">文件</th>
                <th className="px-3 py-2.5 font-medium">UID</th>
                <th className="px-3 py-2.5 text-right font-medium">对局</th>
                <th className="px-3 py-2.5 font-medium">版本</th>
              </tr>
            </thead>
            <tbody>
              {b.files_rows.map((f) => (
                <tr key={f.name} className="border-t">
                  <td className="max-w-[420px] truncate px-4 py-2.5 font-mono text-xs">
                    {f.name}
                  </td>
                  <td className="px-3 py-2.5 text-primary">{f.uid}</td>
                  <td className="px-3 py-2.5 text-right">{f.games}</td>
                  <td className="px-3 py-2.5">{f.version}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
    </AppShell>
  );
}
