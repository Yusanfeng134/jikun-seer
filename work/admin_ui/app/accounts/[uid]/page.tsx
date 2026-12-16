import Link from "next/link";
import { AppShell } from "@/components/dashboard/app-shell";
import { getAccount, getOverview } from "@/lib/admin-api";
import { ArrowLeft } from "lucide-react";
import { saveAccountNoteAction, riskOverrideAction } from "@/app/actions";

const TAGS = ["", "主号", "测试号", "被封", "正常", "其他"];

export const dynamic = "force-dynamic";

export default async function AccountPage({
  params,
}: {
  params: Promise<{ uid: string }>;
}) {
  const { uid } = await params;
  const [detail, ov] = await Promise.all([getAccount(uid), getOverview()]);
  if ("error" in detail) {
    return (
      <AppShell active="accounts" title={`账号 ${uid}`} lastSync={ov.last_sync}>
        <div className="rounded-xl border bg-card p-8 text-center">
          未找到账号 {uid}
          <div className="mt-3">
            <Link href="/accounts" className="text-primary hover:underline">
              返回账号列表
            </Link>
          </div>
        </div>
      </AppShell>
    );
  }
  const d = detail as import("@/lib/admin-api").AccountDetail;
  const a = d.account;
  const cards = [
    { k: "版本", v: a.version },
    { k: "对局", v: a.games },
    { k: "胜率", v: a.games ? `${Math.round((a.wins / a.games) * 100)}%` : "-" },
    { k: "异常", v: a.abnormal },
    { k: "匹配被拒", v: a.match_reject },
    { k: "断线", v: a.disconnect },
    { k: "最近活跃", v: a.last },
  ];
  return (
    <AppShell active="accounts" title={`账号 ${uid}`} lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-5">
        <div className="flex items-center gap-2">
          <Link
            href="/accounts"
            className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="size-4" /> 账号列表
          </Link>
        </div>

        <form
          action={saveAccountNoteAction}
          className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3"
        >
          <input type="hidden" name="uid" value={uid} />
          <span className="text-xs text-muted-foreground">标签/备注</span>
          <select
            name="tag"
            defaultValue={d.notes.tag}
            className="h-9 rounded-md border bg-background px-2 text-sm"
          >
            {TAGS.map((t) => (
              <option key={t || "none"} value={t}>
                {t || "无标签"}
              </option>
            ))}
          </select>
          <input
            name="note"
            defaultValue={d.notes.note}
            placeholder="备注"
            className="h-9 w-64 rounded-md border bg-background px-2 text-sm"
          />
          <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground">
            保存
          </button>
        </form>

        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{uid}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {d.notes.tag || "无标签"}
            {d.notes.note ? ` · ${d.notes.note}` : ""}
          </p>
        </div>

        {d.risk && d.risk.level && d.risk.level !== "normal" && (
          <div
            className={
              "rounded-xl border px-4 py-3 text-sm " +
              (d.risk.level === "restricted"
                ? "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300"
                : d.risk.level === "allow"
                  ? "border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300"
                  : "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300")
            }
          >
            <span className="font-semibold">
              {d.risk.level === "restricted"
                ? "⛔ 疑似受限账号"
                : d.risk.level === "allow"
                  ? "🧪 人工允许测试（不解除服务器限制）"
                  : "👁 重点关注账号"}
            </span>
            <span className="ml-2 text-xs">
              {(d.risk.reasons || []).join("；")}
            </span>
          </div>
        )}

        <form
          action={riskOverrideAction}
          className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3"
        >
          <input type="hidden" name="uid" value={uid} />
          <span className="text-xs text-muted-foreground">人工覆盖</span>
          <input
            name="note"
            placeholder="测试说明（可选，如：允许测试 v1.7.2）"
            className="h-9 w-72 rounded-md border bg-background px-2 text-sm"
          />
          <button
            name="do"
            value="allow"
            className="h-9 rounded-md bg-sky-600 px-3 text-sm font-medium text-white"
          >
            允许测试
          </button>
          <button
            name="do"
            value="clear"
            className="h-9 rounded-md border px-3 text-sm font-medium"
          >
            取消允许
          </button>
          <span className="text-xs text-muted-foreground">
            仅调整后台标记，不解除服务器限制
          </span>
        </form>

        {d.risk_events && d.risk_events.length > 0 && (
          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="flex items-center justify-between border-b px-4 py-3">
              <h3 className="text-sm font-medium">风险事件时间线（最近 50 条）</h3>
              <span className="text-xs text-muted-foreground">
                v1.7.0 结构化埋点
              </span>
            </div>
            <div className="max-h-[320px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2 font-medium">时间</th>
                    <th className="px-3 py-2 font-medium">事件</th>
                    <th className="px-3 py-2 font-medium">详情</th>
                  </tr>
                </thead>
                <tbody>
                  {[...d.risk_events].reverse().map((e, i) => {
                    const skip = new Set([
                      "ts", "ts_ms", "uid", "version", "session", "pid", "kind",
                    ]);
                    const detail = Object.entries(e)
                      .filter(([k, v]) => !skip.has(k) && v !== null && v !== "")
                      .map(([k, v]) => `${k}=${String(v)}`)
                      .join(" ｜ ");
                    return (
                      <tr key={`${String(e.ts_ms)}-${i}`} className="border-t">
                        <td className="whitespace-nowrap px-4 py-2 text-xs text-muted-foreground">
                          {String(e.ts || "")}
                        </td>
                        <td className="px-3 py-2 text-xs">{String(e.kind || "")}</td>
                        <td className="max-w-[640px] px-3 py-2 text-xs text-muted-foreground">
                          {detail}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
          {cards.map((c) => (
            <div key={c.k} className="rounded-xl border bg-card p-3">
              <div className="text-xs text-muted-foreground">{c.k}</div>
              <div className="mt-1 truncate text-lg font-semibold">{String(c.v)}</div>
            </div>
          ))}
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-4 py-3 text-sm font-medium">推广绑定</div>
            <table className="w-full text-sm">
              <tbody>
                <tr className="border-t">
                  <th className="w-44 px-4 py-2.5 text-left font-medium text-muted-foreground">
                    我的推广码
                  </th>
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {d.invite.my_code || "-"}
                  </td>
                </tr>
                <tr className="border-t">
                  <th className="px-4 py-2.5 text-left font-medium text-muted-foreground">
                    我填写的推广码
                  </th>
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {d.invite.fill || "-"}
                  </td>
                </tr>
                <tr className="border-t">
                  <th className="px-4 py-2.5 text-left font-medium text-muted-foreground">
                    邀请人账号
                  </th>
                  <td className="px-4 py-2.5">
                    {d.invite.inviter_uid ? (
                      <Link
                        href={`/accounts/${d.invite.inviter_uid}`}
                        className="text-primary hover:underline"
                      >
                        UID {d.invite.inviter_uid}
                      </Link>
                    ) : (
                      "未填写"
                    )}
                  </td>
                </tr>
                <tr className="border-t">
                  <th className="px-4 py-2.5 text-left font-medium text-muted-foreground">
                    绑定时间
                  </th>
                  <td className="px-4 py-2.5">{d.invite.since || "-"}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-4 py-3 text-sm font-medium">最近异常</div>
            <div className="max-h-[260px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">时间</th>
                    <th className="px-3 py-2 font-medium">类型</th>
                    <th className="px-3 py-2 font-medium">内容</th>
                  </tr>
                </thead>
                <tbody>
                  {d.events.map((e, i) => (
                    <tr key={i} className="border-t">
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-muted-foreground">
                        {e.ts}
                      </td>
                      <td className="px-3 py-2 text-xs">{e.type}</td>
                      <td className="max-w-[420px] truncate px-3 py-2 text-xs">
                        {e.line}
                      </td>
                    </tr>
                  ))}
                  {d.events.length === 0 && (
                    <tr>
                      <td colSpan={3} className="px-3 py-8 text-center text-muted-foreground">
                        无异常记录
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">最近对局</div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">时间</th>
                  <th className="px-3 py-2.5 font-medium">模式</th>
                  <th className="px-3 py-2.5 text-right font-medium">回合</th>
                  <th className="px-3 py-2.5 text-right font-medium">耗时</th>
                  <th className="px-3 py-2.5 text-right font-medium">结果</th>
                  <th className="px-3 py-2.5 text-right font-medium">reason</th>
                </tr>
              </thead>
              <tbody>
                {d.battles.map((b, i) => (
                  <tr key={i} className="border-t">
                    <td className="whitespace-nowrap px-4 py-2.5 text-xs text-muted-foreground">
                      {b.ts}
                    </td>
                    <td className="px-3 py-2.5">{b.mode}</td>
                    <td className="px-3 py-2.5 text-right">{b.rounds}</td>
                    <td className="px-3 py-2.5 text-right">{Math.round(b.dur)}s</td>
                    <td
                      className={
                        "px-3 py-2.5 text-right font-medium " +
                        (b.won
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-rose-600 dark:text-rose-400")
                      }
                    >
                      {b.won ? "胜" : "负"}
                    </td>
                    <td className="px-3 py-2.5 text-right text-xs text-muted-foreground">
                      {String(b.reason)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
