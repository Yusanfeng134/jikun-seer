import { AppShell } from "@/components/dashboard/app-shell";
import { getEnvironments, getOverview } from "@/lib/admin-api";
import { envOverrideAction } from "@/app/actions";
import { Monitor, ShieldAlert, ShieldCheck, Eye, HelpCircle } from "lucide-react";
import Link from "next/link";

export const dynamic = "force-dynamic";

const BADGE: Record<string, { text: string; cls: string }> = {
  contaminated: {
    text: "污染",
    cls: "bg-rose-500/10 text-rose-600 dark:text-rose-400",
  },
  watch: {
    text: "关注",
    cls: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  },
  clean: {
    text: "干净",
    cls: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  },
  allow: {
    text: "测试中",
    cls: "bg-sky-500/10 text-sky-600 dark:text-sky-400",
  },
  unknown: {
    text: "未知",
    cls: "bg-slate-500/10 text-slate-600 dark:text-slate-400",
  },
};

export default async function EnvironmentsPage() {
  const [env, ov] = await Promise.all([getEnvironments(), getOverview()]);
  const c = env.counts;
  return (
    <AppShell active="environments" title="环境登记" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1700px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">环境登记</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            按设备指纹（mid）聚合账号/网络/被拒/异常，自动标记污染环境；更新于{" "}
            {env.updated || "-"}
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
          {[
            { label: "环境总数", value: c.total, icon: Monitor },
            { label: "污染", value: c.contaminated, icon: ShieldAlert },
            { label: "关注", value: c.watch, icon: Eye },
            { label: "测试中", value: c.allow, icon: Monitor },
            { label: "干净", value: c.clean, icon: ShieldCheck },
            { label: "未知", value: c.unknown, icon: HelpCircle },
          ].map((it) => (
            <div key={it.label} className="rounded-xl border bg-card p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs text-muted-foreground">{it.label}</span>
                <it.icon className="size-4 text-muted-foreground" />
              </div>
              <div className="mt-2 text-2xl font-semibold">{it.value}</div>
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-700 dark:text-amber-300">
          环境 = 设备指纹 mid；同一 mid 下多个账号会被关联。公网 IP 来自 v1.9.1+
          客户端哈希上报，旧版本可能为空。新号进入“污染/关注”环境前会预警。
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">环境ID</th>
                  <th className="px-3 py-2.5 font-medium">状态</th>
                  <th className="px-3 py-2.5 font-medium">设备指纹 mid</th>
                  <th className="px-3 py-2.5 font-medium">账号</th>
                  <th className="px-3 py-2.5 font-medium">公网IP哈希</th>
                  <th className="px-3 py-2.5 text-right font-medium">局数</th>
                  <th className="px-3 py-2.5 text-right font-medium">被拒</th>
                  <th className="px-3 py-2.5 text-right font-medium">异常</th>
                  <th className="px-3 py-2.5 font-medium">最近</th>
                  <th className="px-3 py-2.5 font-medium">原因</th>
                  <th className="px-3 py-2.5 font-medium">人工覆盖</th>
                </tr>
              </thead>
              <tbody>
                {env.rows.map((r) => {
                  const b = BADGE[r.level] || BADGE.unknown;
                  return (
                    <tr key={r.env_id} className="border-t align-top">
                      <td className="whitespace-nowrap px-4 py-3 font-mono text-xs">
                        {r.env_id}
                      </td>
                      <td className="px-3 py-3">
                        <span className={`rounded px-1.5 py-0.5 text-xs ${b.cls}`}>
                          {b.text}
                        </span>
                      </td>
                      <td className="max-w-[210px] px-3 py-3 font-mono text-[11px] text-muted-foreground">
                        {r.mid || "（无指纹）"}
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex flex-wrap gap-1">
                          {r.accounts.map((uid) => (
                            <Link
                              key={uid}
                              href={`/accounts/${uid}`}
                              className="rounded bg-muted px-1.5 py-0.5 text-xs text-primary hover:underline"
                            >
                              {uid}
                            </Link>
                          ))}
                        </div>
                      </td>
                      <td className="max-w-[180px] px-3 py-3 font-mono text-[11px] text-muted-foreground">
                        {r.last_pub_ip_hash
                          ? r.last_pub_ip_hash.slice(0, 16) + "…"
                          : "无数据"}
                        {r.pub_ips.length > 1 && (
                          <span className="ml-1 text-[10px]">
                            (+{r.pub_ips.length - 1})
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-3 text-right">{r.games}</td>
                      <td className="px-3 py-3 text-right">
                        {r.rejects_total > 0 ? (
                          <span className="font-medium text-rose-600 dark:text-rose-400">
                            {r.rejects_total}
                          </span>
                        ) : (
                          0
                        )}
                      </td>
                      <td className="px-3 py-3 text-right">{r.anomalies}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-xs text-muted-foreground">
                        {r.last || "-"}
                      </td>
                      <td className="max-w-[300px] px-3 py-3 text-xs text-muted-foreground">
                        {r.reasons.length ? r.reasons.join("；") : "-"}
                      </td>
                      <td className="px-3 py-3">
                        <form
                          action={envOverrideAction}
                          className="flex min-w-[220px] flex-col gap-1"
                        >
                          <input type="hidden" name="env_id" value={r.env_id} />
                          <input
                            name="note"
                            placeholder="说明（可选）"
                            defaultValue={r.override_note || ""}
                            className="h-7 rounded border bg-background px-1.5 text-[11px]"
                          />
                          <div className="flex gap-1">
                            <button
                              name="do"
                              value="allow"
                              className="rounded bg-sky-600 px-1.5 py-0.5 text-[11px] text-white"
                            >
                              允许测试
                            </button>
                            <button
                              name="do"
                              value="clean"
                              className="rounded bg-emerald-600 px-1.5 py-0.5 text-[11px] text-white"
                            >
                              标记干净
                            </button>
                            <button
                              name="do"
                              value="clear"
                              className="rounded border px-1.5 py-0.5 text-[11px]"
                            >
                              取消
                            </button>
                          </div>
                        </form>
                      </td>
                    </tr>
                  );
                })}
                {env.rows.length === 0 && (
                  <tr>
                    <td
                      colSpan={11}
                      className="px-4 py-12 text-center text-muted-foreground"
                    >
                      暂无环境数据：等客户端上传日志后自动登记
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
