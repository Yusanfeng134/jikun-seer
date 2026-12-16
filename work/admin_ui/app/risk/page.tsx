import { AppShell } from "@/components/dashboard/app-shell";
import { getOverview, getRisk, getRiskTimeline } from "@/lib/admin-api";
import { riskAction } from "@/app/actions";
import { ShieldAlert } from "lucide-react";

export const dynamic = "force-dynamic";

function num(v: unknown) {
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
}

export default async function RiskPage() {
  const [rk, ov, tl] = await Promise.all([
    getRisk(),
    getOverview(),
    getRiskTimeline("", "", 200),
  ]);
  const cfg = rk.cfg as Record<string, unknown>;
  const el = rk.eligible;
  const suspicious = el.suspicious || [];
  const pending = el.pending || [];
  const groups = Object.entries(el.mid_groups || {}).filter(
    ([, uids]) => (uids as string[]).length >= 2
  );
  const risk = rk.risk as Record<string, unknown>;
  const exclude = (risk.exclude as string[]) || [];
  return (
    <AppShell active="risk" title="风控" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">风控中心</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            推广奖励守门：有效新用户、同机多号、观察期与排除名单
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[
            ["最少对局", num(cfg.min_games)],
            ["同机同码上限", num(cfg.mid_per_code)],
            ["观察期(天)", num(cfg.delay_days)],
            ["单推广人日上限", num(cfg.daily_cap)],
          ].map(([k, v]) => (
            <div key={String(k)} className="rounded-xl border bg-card p-4">
              <div className="text-xs text-muted-foreground">{k}</div>
              <div className="mt-1 text-2xl font-semibold">{v}</div>
            </div>
          ))}
        </div>

        <div className="flex items-center gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-700 dark:text-amber-300">
          <ShieldAlert className="size-4 shrink-0" />
          <span>
            可疑 {suspicious.length} 条 · 观察期 {pending.length} 条 · 同机多号{" "}
            {groups.length} 组 · 排除名单 {exclude.length} 个
          </span>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="flex items-center justify-between border-b px-4 py-3">
            <h3 className="text-sm font-medium">风险事件时间线</h3>
            <span className="text-xs text-muted-foreground">
              共 {tl.total} 条 · 最近 200 条
            </span>
          </div>
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">时间</th>
                  <th className="px-3 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 font-medium">事件</th>
                  <th className="px-3 py-2.5 font-medium">详情</th>
                  <th className="px-3 py-2.5 font-medium">版本</th>
                </tr>
              </thead>
              <tbody>
                {tl.rows.map((e, i) => {
                  const kind = String(e.kind || "");
                  const labelMap: Record<string, string> = {
                    enter_peak_attempt: "尝试进巅峰",
                    enter_peak_ok: "进巅峰成功",
                    enter_peak_rejected: "进巅峰被拒(45137)",
                    enter_peak_timeout: "进巅峰超时",
                    enter_peak_blocked: "进巅峰被拦",
                    match_found: "匹配成功",
                    match_rejected_45139: "匹配被拒(45139)",
                    match_rejected: "匹配被拒",
                    match_timeout: "匹配超时",
                    bp_fallback: "BP 服务器兜底",
                    hp_unknown: "HP未下发/无动作",
                    anomaly_abort: "异常收尾",
                    risk_abort: "风控收尾",
                    cooldown_set: "设置冷却",
                    session_closed: "会话被关闭",
                    session_open: "会话开始",
                    account_switch: "同机切号",
                    system_message: "系统消息",
                    network_context: "网络环境",
                    network_pub_ip: "公网IP哈希",
                  };
                  const detail: string[] = [];
                  const push = (k: string) => {
                    if (e[k] !== undefined && e[k] !== null && e[k] !== "") {
                      detail.push(`${k}=${String(e[k])}`);
                    }
                  };
                  [
                    "code", "reason", "attempt", "gap_s", "reject_streak",
                    "resp_ms", "wait_s", "delay_s", "streak", "skill",
                    "minutes", "others", "keyword", "text", "cmd",
                    "server_port", "server_ip_hash", "local_ip_hash",
                    "pub_ip_hash",
                  ].forEach(push);
                  return (
                    <tr key={`${String(e.ts_ms)}-${i}`} className="border-t">
                      <td className="whitespace-nowrap px-4 py-2.5 text-xs text-muted-foreground">
                        {String(e.ts || "")}
                      </td>
                      <td className="px-3 py-2.5 text-primary">
                        {String(e.uid || "")}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs">
                        {labelMap[kind] || kind}
                      </td>
                      <td className="max-w-[520px] px-3 py-2.5 text-xs text-muted-foreground">
                        {detail.join(" ｜ ")}
                      </td>
                      <td className="px-3 py-2.5 text-xs">
                        {String(e.version || "")}
                      </td>
                    </tr>
                  );
                })}
                {tl.rows.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-muted-foreground">
                      暂无结构化风险事件；客户端 v1.7.0 上传后出现
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="flex items-center justify-between border-b px-4 py-3">
            <h3 className="text-sm font-medium">自动标记账号</h3>
            <span className="text-xs text-muted-foreground">
              受限 {(rk.auto_flags || []).filter((x) => x.level === "restricted").length} ·
              关注 {(rk.auto_flags || []).filter((x) => x.level === "watch").length}
            </span>
          </div>
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 font-medium">UID</th>
                <th className="px-3 py-2.5 font-medium">标记</th>
                <th className="px-3 py-2.5 font-medium">原因</th>
                <th className="px-3 py-2.5 text-right font-medium">被拒</th>
                <th className="px-3 py-2.5 text-right font-medium">异常</th>
                <th className="px-3 py-2.5 text-right font-medium">最近</th>
              </tr>
            </thead>
            <tbody>
              {(rk.auto_flags || []).map((x) => (
                <tr key={x.uid} className="border-t">
                  <td className="px-4 py-2.5 text-primary">
                    <a href={`/accounts/${x.uid}`} className="hover:underline">
                      {x.uid}
                    </a>
                  </td>
                  <td className="px-3 py-2.5">
                    <span
                      className={
                        "rounded px-1.5 py-0.5 text-xs " +
                        (x.level === "restricted"
                          ? "bg-rose-500/10 text-rose-600 dark:text-rose-400"
                          : x.level === "allow"
                            ? "bg-sky-500/10 text-sky-600 dark:text-sky-400"
                            : "bg-amber-500/10 text-amber-600 dark:text-amber-400")
                      }
                    >
                      {x.label}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-xs text-muted-foreground">
                    {(x.reasons || []).join("；")}
                  </td>
                  <td className="px-3 py-2.5 text-right">{x.reject}</td>
                  <td className="px-3 py-2.5 text-right">{x.abnormal}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right text-xs text-muted-foreground">
                    {x.last}
                  </td>
                </tr>
              ))}
              {(rk.auto_flags || []).length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-muted-foreground">
                    暂无自动标记账号
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">可疑 / 排除原因</div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 font-medium">推广码</th>
                  <th className="px-3 py-2.5 font-medium">原因</th>
                </tr>
              </thead>
              <tbody>
                {[...suspicious, ...pending].map((it, i) => (
                  <tr key={i} className="border-t">
                    <td className="px-4 py-2.5 text-primary">
                      {String((it as Record<string, unknown>).uid || "-")}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-xs">
                      {String((it as Record<string, unknown>).code || "-")}
                    </td>
                    <td className="px-3 py-2.5 text-xs text-muted-foreground">
                      {String((it as Record<string, unknown>).reason || "-")}
                    </td>
                  </tr>
                ))}
                {suspicious.length + pending.length === 0 && (
                  <tr>
                    <td colSpan={3} className="px-4 py-10 text-center text-muted-foreground">
                      暂无可疑账号
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-4 py-3 text-sm font-medium">同机多账号</div>
            <div className="max-h-[360px] overflow-auto p-4">
              {groups.length === 0 && (
                <div className="py-8 text-center text-sm text-muted-foreground">
                  暂未发现同机多账号
                </div>
              )}
              {groups.map(([mid, uids]) => (
                <div key={mid} className="mb-3 rounded-lg border p-3">
                  <div className="font-mono text-xs text-muted-foreground">{mid}</div>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {(uids as string[]).map((u) => (
                      <a
                        key={u}
                        href={`/accounts/${u}`}
                        className="rounded bg-muted px-2 py-0.5 text-xs text-primary hover:underline"
                      >
                        {u}
                      </a>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-4 py-3 text-sm font-medium">风控参数与排除名单</div>
            <div className="space-y-4 p-4 text-sm">
              <form action={riskAction} className="grid grid-cols-2 gap-2">
                <input type="hidden" name="action" value="cfg" />
                {[
                  ["min_games", "最少对局", num(cfg.min_games) || 3],
                  ["mid_per_code", "同机同码上限", num(cfg.mid_per_code) || 1],
                  ["delay_days", "观察期(天)", num(cfg.delay_days) || 1],
                  ["daily_cap", "单推广人日上限", num(cfg.daily_cap) || 3],
                ].map(([k, label, val]) => (
                  <label key={String(k)} className="text-xs text-muted-foreground">
                    {label}
                    <input
                      name={String(k)}
                      type="number"
                      defaultValue={Number(val)}
                      className="mt-1 h-8 w-full rounded-md border bg-background px-2 text-sm text-foreground"
                    />
                  </label>
                ))}
                <button className="col-span-2 h-8 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90">
                  保存风控参数
                </button>
              </form>

              <form action={riskAction} className="space-y-2 border-t pt-3">
                <input type="hidden" name="action" value="exclude" />
                <label className="block text-xs text-muted-foreground">
                  排除名单 UID（每行一个或逗号分隔，共 {exclude.length} 个）
                  <textarea
                    name="exclude"
                    rows={4}
                    defaultValue={exclude.join("\n")}
                    placeholder="每行输入一个 UID"
                    className="mt-1 w-full rounded-md border bg-background p-2 font-mono text-xs text-foreground"
                  />
                </label>
                <button className="h-8 rounded-md border bg-background px-3 text-xs font-medium hover:bg-muted">
                  更新排除名单
                </button>
              </form>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
