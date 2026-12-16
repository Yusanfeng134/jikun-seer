import Link from "next/link";
import { AppShell } from "@/components/dashboard/app-shell";
import { getCooldowns, getOverview } from "@/lib/admin-api";
import { cooldownClearAction } from "@/app/actions";
import { Snowflake, Clock, CheckCircle2, ShieldAlert } from "lucide-react";

export const dynamic = "force-dynamic";

function fmtTs(ts: number) {
  try {
    return new Date(ts * 1000).toLocaleString("zh-CN", { hour12: false });
  } catch {
    return "-";
  }
}

function fmtRemain(s: number) {
  const n = Math.max(0, Math.floor(s || 0));
  return `${String(Math.floor(n / 60)).padStart(2, "0")}:${String(n % 60).padStart(2, "0")}`;
}

export default async function CooldownsPage() {
  const [cd, ov] = await Promise.all([getCooldowns(), getOverview()]);
  const active = cd.rows.filter((r) => r.remaining_s > 0);
  const cleared = cd.rows.filter((r) => r.cleared);
  const clearList = Object.entries(cd.clears || {})
    .map(([uid, v]) => ({ uid, ts: Number(v?.ts || 0), note: String(v?.note || "") }))
    .sort((a, b) => b.ts - a.ts);
  return (
    <AppShell active="cooldowns" title="冷却管理" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1600px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">冷却管理</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            查看最近本地冷却事件，并后台解除账号冷却；更新于 {cd.updated || "-"}
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[
            { label: "账号总数", value: cd.rows.length, icon: Clock },
            { label: "仍在冷却", value: active.length, icon: Snowflake },
            { label: "后台已解除", value: cleared.length, icon: CheckCircle2 },
            { label: "最近有冷却事件", value: cd.rows.filter((r) => r.last_kind).length, icon: ShieldAlert },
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

        <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 px-4 py-3 text-xs text-sky-700 dark:text-sky-300">
          后台解除会写入 <code>seer/cooldown_clear.json</code>；<b>客户端 v1.9.6+</b> 登录/开始前读取并清除本地冷却。
          v1.9.5 及以下仍只认本机 <code>risk_&lt;uid&gt;.json</code>，后台解除暂不生效。解除只清本地冷却，不解除服务器端 45137/45139 限制。
        </div>

        {clearList.length > 0 && (
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-700 dark:text-emerald-300">
            后台解除记录：{" "}
            {clearList.slice(0, 5).map((c) => (
              <span key={c.uid} className="mr-3 whitespace-nowrap">
                {c.uid} @ {fmtTs(c.ts)}
                {c.note ? `（${c.note}）` : ""}
              </span>
            ))}
            <div className="mt-1 text-emerald-700/80 dark:text-emerald-300/80">
              已写入 OSS；客户端 v1.9.6+ 会在开始前/轮询读取并清除本地冷却。当前 v1.9.5 不读取，仍按本机冷却时间拦截。
            </div>
          </div>
        )}

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 font-medium">风险</th>
                  <th className="px-3 py-2.5 font-medium">最近冷却</th>
                  <th className="px-3 py-2.5 font-medium">时间</th>
                  <th className="px-3 py-2.5 font-medium">冷却至</th>
                  <th className="px-3 py-2.5 font-medium">剩余</th>
                  <th className="px-3 py-2.5 font-medium">后台解除</th>
                  <th className="px-3 py-2.5 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {cd.rows.map((r) => (
                  <tr key={r.uid} className="border-t align-top">
                    <td className="whitespace-nowrap px-4 py-3">
                      <Link href={`/accounts/${r.uid}`} className="text-primary hover:underline">
                        {r.uid}
                      </Link>
                      <div className="text-[11px] text-muted-foreground">
                        v{r.version} · {r.games} 局
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <span
                        className={
                          "rounded px-1.5 py-0.5 text-xs " +
                          (r.risk_level === "restricted"
                            ? "bg-rose-500/10 text-rose-600 dark:text-rose-400"
                            : r.risk_level === "allow"
                              ? "bg-sky-500/10 text-sky-600 dark:text-sky-400"
                              : r.risk_level === "watch"
                                ? "bg-amber-500/10 text-amber-600 dark:text-amber-400"
                                : "bg-muted text-muted-foreground")
                        }
                      >
                        {r.risk_level === "restricted"
                          ? "受限"
                          : r.risk_level === "allow"
                            ? "测试中"
                            : r.risk_level === "watch"
                              ? "关注"
                              : "正常"}
                      </span>
                    </td>
                    <td className="max-w-[280px] px-3 py-3 text-xs">
                      {r.reason || "-"}
                      {r.minutes ? (
                        <span className="ml-1 text-muted-foreground">({r.minutes} 分钟)</span>
                      ) : null}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs text-muted-foreground">
                      {r.last_ts || "-"}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs text-muted-foreground">
                      {r.until || "-"}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs">
                      {r.remaining_s > 0 ? (
                        <span className="font-medium text-rose-600 dark:text-rose-400">
                          {fmtRemain(r.remaining_s)}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">-</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs">
                      {r.cleared ? (
                        <span className="text-emerald-600 dark:text-emerald-400">
                          已解除 {r.cleared_ts}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">-</span>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      <form
                        action={cooldownClearAction}
                        className="flex min-w-[210px] flex-col gap-1"
                      >
                        <input type="hidden" name="uid" value={r.uid} />
                        <input
                          name="note"
                          placeholder="说明（可选）"
                          defaultValue={r.clear_note || ""}
                          className="h-7 rounded border bg-background px-1.5 text-[11px]"
                        />
                        <div className="flex gap-1">
                          <button
                            name="do"
                            value="clear"
                            className="rounded bg-sky-600 px-2 py-1 text-[11px] text-white"
                          >
                            后台解除
                          </button>
                          <button
                            name="do"
                            value="undo"
                            className="rounded border px-2 py-1 text-[11px]"
                          >
                            撤销
                          </button>
                        </div>
                      </form>
                    </td>
                  </tr>
                ))}
                {cd.rows.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-4 py-12 text-center text-muted-foreground">
                      暂无冷却记录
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
