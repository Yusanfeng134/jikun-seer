import Link from "next/link";
import { AppShell } from "@/components/dashboard/app-shell";
import { StatsCards } from "@/components/dashboard/stats-cards";
import { OverviewCharts } from "@/components/dashboard/overview-charts";
import { AccountsTable } from "@/components/dashboard/accounts-table";
import { ADMIN_API, getAccounts, getOverview } from "@/lib/admin-api";
import { syncNowAction } from "@/app/actions";
import { AlertTriangle, ArrowUpRight, RefreshCw } from "lucide-react";

export const dynamic = "force-dynamic";

export default async function Page() {
  const [ov, acc] = await Promise.all([
    getOverview(),
    getAccounts("per_page=8&sort=games&order=desc"),
  ]);

  return (
    <AppShell active="overview" title="概览" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1600px] space-y-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">
              鸡坤PVP助手 · 数据看板
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {ov.stats.battles} 局对局 · {ov.stats.accounts} 个账号 · 今日{" "}
              {ov.stats.today_games} 局
            </p>
          </div>
          <div className="flex items-center gap-2">
            <a
              href={`${ADMIN_API}/export?type=accounts`}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border bg-background px-3 text-sm font-medium hover:bg-muted"
            >
              导出账号 <ArrowUpRight className="size-3.5" />
            </a>
            <form action={syncNowAction}>
              <button
                type="submit"
                className="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3 text-sm font-medium text-primary-foreground hover:bg-primary/90"
              >
                <RefreshCw className="size-3.5" /> 立即同步
              </button>
            </form>
          </div>
        </div>

        {ov.alerts.length > 0 && (
          <div className="space-y-2">
            {ov.alerts.map((a, i) => (
              <div
                key={i}
                className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-700 dark:text-amber-300"
              >
                <AlertTriangle className="mt-0.5 size-4 shrink-0" />
                <span>{a.text}</span>
              </div>
            ))}
          </div>
        )}

        <StatsCards stats={ov.stats} />
        <OverviewCharts daily={ov.daily} />
        <AccountsTable rows={acc.rows} />

        <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
          <div className="overflow-hidden rounded-xl border border-border bg-card xl:col-span-2">
            <div className="flex items-center justify-between border-b px-4 py-3">
              <h3 className="text-sm font-medium">最近对局</h3>
              <Link
                href="/accounts"
                className="text-xs font-medium text-primary hover:underline"
              >
                账号列表
              </Link>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">时间</th>
                    <th className="px-3 py-2.5 font-medium">UID</th>
                    <th className="px-3 py-2.5 font-medium">模式</th>
                    <th className="px-3 py-2.5 text-right font-medium">回合</th>
                    <th className="px-3 py-2.5 text-right font-medium">耗时</th>
                    <th className="px-3 py-2.5 text-right font-medium">结果</th>
                  </tr>
                </thead>
                <tbody>
                  {ov.recent.map((b) => (
                    <tr key={`${b.ts}-${b.uid}`} className="border-t">
                      <td className="whitespace-nowrap px-4 py-2 text-xs text-muted-foreground">
                        {b.ts}
                      </td>
                      <td className="px-3 py-2">
                        <Link
                          href={`/accounts/${b.uid}`}
                          className="text-primary hover:underline"
                        >
                          {b.uid}
                        </Link>
                      </td>
                      <td className="px-3 py-2">{b.mode}</td>
                      <td className="px-3 py-2 text-right">{b.rounds}</td>
                      <td className="px-3 py-2 text-right text-muted-foreground">
                        {Math.round(b.dur)}s
                      </td>
                      <td
                        className={
                          "px-3 py-2 text-right font-medium " +
                          (b.won
                            ? "text-emerald-600 dark:text-emerald-400"
                            : "text-rose-600 dark:text-rose-400")
                        }
                      >
                        {b.won ? "胜" : "负"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-xl border border-border bg-card">
            <div className="border-b px-4 py-3">
              <h3 className="text-sm font-medium">版本分布</h3>
            </div>
            <div className="space-y-3 p-4">
              {ov.versions.slice(0, 8).map((v) => {
                const max = Math.max(...ov.versions.map((x) => x.accounts), 1);
                return (
                  <div key={v.version} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium">v{v.version}</span>
                      <span className="text-muted-foreground">
                        {v.accounts} 个账号 · {v.games} 局
                      </span>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full rounded-full bg-primary"
                        style={{ width: `${(v.accounts / max) * 100}%` }}
                      />
                    </div>
                  </div>
                );
              })}
              <p className="pt-1 text-[11px] text-muted-foreground">
                最新 v{ov.latest_version || "-"} 覆盖率{" "}
                {ov.latest_coverage.toFixed(0)}%
              </p>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
