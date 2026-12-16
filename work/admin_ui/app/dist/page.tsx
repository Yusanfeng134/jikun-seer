import { AppShell } from "@/components/dashboard/app-shell";
import { getDist, getOverview } from "@/lib/admin-api";
import { distAction } from "@/app/actions";
import { HandCoins, Users, BadgeCheck, Activity } from "lucide-react";

export const dynamic = "force-dynamic";

export default async function DistPage() {
  const [dist, ov] = await Promise.all([getDist(), getOverview()]);
  const totals = dist.promoters.reduce(
    (acc, p) => ({
      users: acc.users + p.users,
      valid: acc.valid + p.valid_new,
      reward: acc.reward + p.reward,
      active: acc.active + p.active,
      bound: acc.bound + (p.bound || 0),
      qualified: acc.qualified + (p.qualified || 0),
    }),
    { users: 0, valid: 0, reward: 0, active: 0, bound: 0, qualified: 0 }
  );
  return (
    <AppShell active="dist" title="分销" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1600px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">分销管理</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            推广码与账号绑定 · 共 {dist.promoters.length} 个推广码
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[
            { label: "推广者", value: dist.promoters.length, icon: HandCoins },
            { label: "邀请用户", value: totals.users, icon: Users },
            { label: "有效新用户", value: totals.valid, icon: BadgeCheck },
            { label: "合格推广人数", value: totals.qualified, icon: BadgeCheck },
            { label: "活跃用户", value: totals.active, icon: Activity },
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

        <div className="rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">添加推广人</div>
          <form
            action={distAction}
            className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5"
          >
            <input type="hidden" name="action" value="add" />
            <label className="text-xs text-muted-foreground">
              推广码（留空自动生成）
              <input name="code" className="mt-1 h-9 w-full rounded-md border bg-background px-2 font-mono text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              名称
              <input name="name" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              联系方式
              <input name="contact" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              新用户单价 (留空用默认)
              <input name="rate_new" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
            </label>
            <div className="flex items-end">
              <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90">
                添加
              </button>
            </div>
          </form>
        </div>

        <div className="rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">
            推广人数规则（客户端显示“合格推广人数”）
          </div>
          <form action={distAction} className="flex flex-wrap items-end gap-3 p-4">
            <input type="hidden" name="action" value="cfg_modes" />
            <label className="text-xs text-muted-foreground">
              3v3 最少局数
              <input name="min_3v3" defaultValue={String(dist.cfg.min_3v3 ?? 3)}
                className="mt-1 h-9 w-24 rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              6v6 最少局数
              <input name="min_6v6" defaultValue={String(dist.cfg.min_6v6 ?? 2)}
                className="mt-1 h-9 w-24 rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              最少总对局
              <input name="min_games" defaultValue={String(dist.cfg.min_games ?? 3)}
                className="mt-1 h-9 w-24 rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              分佣级数
              <input name="max_level" defaultValue={String(dist.cfg.max_level ?? 3)}
                className="mt-1 h-9 w-20 rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              L2 新增比例
              <input name="l2_new_pct" defaultValue={String(dist.cfg.l2_new_pct ?? 0.3)}
                className="mt-1 h-9 w-20 rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              L2 活跃比例
              <input name="l2_active_pct" defaultValue={String(dist.cfg.l2_active_pct ?? 0.2)}
                className="mt-1 h-9 w-20 rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              L3 新增比例
              <input name="l3_new_pct" defaultValue={String(dist.cfg.l3_new_pct ?? 0.1)}
                className="mt-1 h-9 w-20 rounded-md border bg-background px-2 text-sm" />
            </label>
            <label className="text-xs text-muted-foreground">
              L3 活跃比例
              <input name="l3_active_pct" defaultValue={String(dist.cfg.l3_active_pct ?? 0.05)}
                className="mt-1 h-9 w-20 rounded-md border bg-background px-2 text-sm" />
            </label>
            <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground">
              保存规则
            </button>
          </form>
          <div className="flex flex-wrap items-center gap-3 border-t px-4 py-3">
            <span className="text-xs text-muted-foreground">
              合格：3v3≥{String(dist.cfg.min_3v3 ?? 3)} 局、6v6≥{String(dist.cfg.min_6v6 ?? 2)} 局；
              L2/L3 只统计中间人合格的链路，且排除同机/自邀/环
            </span>
            <form action={distAction} className="ml-auto">
              <input type="hidden" name="action" value="publish_stats" />
              <button className="h-9 rounded-md border px-4 text-sm font-medium hover:bg-accent">
                发布推广统计到客户端
              </button>
            </form>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-xl border bg-card">
            <div className="border-b px-4 py-3 text-sm font-medium">编辑推广人</div>
            <form
              action={distAction}
              className="grid grid-cols-1 gap-2 p-4 sm:grid-cols-2"
            >
              <input type="hidden" name="action" value="edit" />
              <label className="text-xs text-muted-foreground sm:col-span-2">
                选择推广码
                <select
                  name="orig"
                  className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm"
                >
                  {dist.promoters.map((p) => (
                    <option key={p.code} value={p.code}>
                      {p.code} · {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-muted-foreground">
                名称
                <input name="name" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
              </label>
              <label className="text-xs text-muted-foreground">
                联系方式
                <input name="contact" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
              </label>
              <label className="text-xs text-muted-foreground">
                绑定账号 UID
                <input name="owner_uid" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
              </label>
              <label className="text-xs text-muted-foreground">
                新用户单价
                <input name="rate_new" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
              </label>
              <label className="text-xs text-muted-foreground">
                活跃单价
                <input name="rate_active" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
              </label>
              <label className="text-xs text-muted-foreground">
                备注
                <input name="note" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
              </label>
              <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground sm:col-span-2">
                保存修改
              </button>
            </form>
          </div>

          <div className="space-y-4">
            <div className="rounded-xl border bg-card">
              <div className="border-b px-4 py-3 text-sm font-medium">结算推广奖励</div>
              <form action={distAction} className="grid grid-cols-2 gap-2 p-4">
                <input type="hidden" name="action" value="pay" />
                <label className="text-xs text-muted-foreground">
                  推广码
                  <select name="code" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm">
                    {dist.promoters.map((p) => (
                      <option key={p.code} value={p.code}>{p.code}</option>
                    ))}
                  </select>
                </label>
                <label className="text-xs text-muted-foreground">
                  结算金额
                  <input name="amount" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
                </label>
                <button className="h-9 rounded-md border bg-background px-4 text-sm font-medium hover:bg-muted">
                  记录结算
                </button>
              </form>
            </div>
            <div className="rounded-xl border bg-card">
              <div className="border-b px-4 py-3 text-sm font-medium">奖励规则</div>
              <form action={distAction} className="grid grid-cols-2 gap-2 p-4">
                <input type="hidden" name="action" value="cfg" />
                {[
                  ["price_new", "新用户单价", "3.0"],
                  ["price_active", "活跃单价", "2.0"],
                  ["active_min_games", "活跃判定局数", "3"],
                  ["min_games", "风控最少对局", "3"],
                  ["mid_per_code", "同机同码上限", "1"],
                  ["delay_days", "观察期(天)", "1"],
                  ["daily_cap", "单推广人日上限", "3"],
                ].map(([k, label, def]) => (
                  <label key={k} className="text-xs text-muted-foreground">
                    {label}
                    <input
                      name={k}
                      defaultValue={String((dist.cfg as Record<string, unknown>)[k] ?? def)}
                      className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm"
                    />
                  </label>
                ))}
                <button className="col-span-2 h-9 rounded-md border bg-background px-4 text-sm font-medium hover:bg-muted">
                  保存规则
                </button>
              </form>
            </div>
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="flex items-center justify-between border-b px-4 py-3">
            <div>
              <h3 className="text-sm font-medium">推广者账号绑定</h3>
              <p className="mt-0.5 text-xs text-muted-foreground">
                自助推广码按 UID 自动绑定；有效新用户/活跃/奖励来自风控统计
              </p>
            </div>
            <div className="text-right text-xs text-muted-foreground">
              已归因账号 {dist.invites}
              <br />
              预估奖励 {totals.reward.toFixed(2)} 元
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">推广码</th>
                  <th className="px-3 py-2.5 font-medium">绑定账号</th>
                  <th className="px-3 py-2.5 font-medium">推广人</th>
                  <th className="px-3 py-2.5 font-medium">账号状态</th>
                  <th className="px-3 py-2.5 text-right font-medium">直推</th>
                  <th className="px-3 py-2.5 text-right font-medium">二级</th>
                  <th className="px-3 py-2.5 text-right font-medium">三级</th>
                  <th className="px-3 py-2.5 text-right font-medium">合格</th>
                  <th className="px-3 py-2.5 text-right font-medium">本周新增</th>
                  <th className="px-3 py-2.5 text-right font-medium">预估奖励</th>
                  <th className="px-3 py-2.5 font-medium">联系方式</th>
                </tr>
              </thead>
              <tbody>
                {dist.promoters.map((p) => (
                  <tr key={p.code} className="border-t hover:bg-muted/30">
                    <td className="px-4 py-2.5 font-mono text-xs">{p.code}</td>
                    <td className="px-3 py-2.5">
                      {p.owner_uid ? (
                        <a
                          href={`/accounts/${p.owner_uid}`}
                          className="font-medium text-primary hover:underline"
                        >
                          UID {p.owner_uid}
                        </a>
                      ) : (
                        <span className="text-muted-foreground">未绑定</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5">{p.name}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground">
                      {p.owner_version ? `v${p.owner_version}` : "-"} ·{" "}
                      {p.owner_games} 局 · {p.owner_last || "从未活跃"}
                    </td>
                    <td className="px-3 py-2.5 text-right">{p.direct}</td>
                    <td className="px-3 py-2.5 text-right">{p.l2}</td>
                    <td className="px-3 py-2.5 text-right">{p.l3}</td>
                    <td className="px-3 py-2.5 text-right font-medium">{p.qualified}</td>
                    <td className="px-3 py-2.5 text-right">{p.week_new}</td>
                    <td className="px-3 py-2.5 text-right font-medium">
                      {p.reward.toFixed(2)} 元
                    </td>
                    <td className="px-3 py-2.5 text-xs text-muted-foreground">
                      {p.contact || "-"}
                    </td>
                  </tr>
                ))}
                {dist.promoters.length === 0 && (
                  <tr>
                    <td
                      colSpan={10}
                      className="px-4 py-12 text-center text-muted-foreground"
                    >
                      暂无推广码数据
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
