import Link from "next/link";
import { AppShell } from "@/components/dashboard/app-shell";
import { getAccounts, getOverview } from "@/lib/admin-api";
import { Search } from "lucide-react";
import { batchTagAction, saveAccountNoteAction } from "@/app/actions";
import { SelectAllCheckbox } from "@/components/select-all";

const TAGS = ["", "主号", "测试号", "被封", "正常", "其他"];

export const dynamic = "force-dynamic";

type SP = Promise<Record<string, string | string[] | undefined>>;

function one(v: string | string[] | undefined, d = "") {
  return Array.isArray(v) ? v[0] || d : v || d;
}

export default async function AccountsPage({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const params = new URLSearchParams();
  for (const k of ["uid", "ver", "status", "sort", "order", "page", "per_page"]) {
    const v = one(sp[k]);
    if (v) params.set(k, v);
  }
  if (!params.get("per_page")) params.set("per_page", "20");
  if (!params.get("sort")) params.set("sort", "games");
  if (!params.get("order")) params.set("order", "desc");
  const [data, ov] = await Promise.all([
    getAccounts(params.toString()),
    getOverview(),
  ]);
  const qs = params.toString();
  const pageLink = (p: number) => {
    const next = new URLSearchParams(qs);
    next.set("page", String(p));
    return `/accounts?${next.toString()}`;
  };

  return (
    <AppShell active="accounts" title="账号" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1600px] space-y-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-xl font-semibold tracking-tight">账号列表</h1>
          <p className="text-sm text-muted-foreground">
            共 {data.total_accounts} 个账号，筛选后 {data.filtered} 个 · 第{" "}
            {data.page}/{data.pages} 页
          </p>
        </div>

        <form
          method="get"
          action="/accounts"
          className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3"
        >
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              name="uid"
              defaultValue={one(sp.uid)}
              placeholder="UID"
              className="h-9 w-36 rounded-md border bg-background pl-8 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring"
            />
          </div>
          <select
            name="ver"
            defaultValue={one(sp.ver)}
            className="h-9 rounded-md border bg-background px-2 text-sm"
          >
            <option value="">全部版本</option>
            {data.versions.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
          <select
            name="status"
            defaultValue={one(sp.status, "all") || "all"}
            className="h-9 rounded-md border bg-background px-2 text-sm"
          >
            <option value="all">全部状态</option>
            <option value="issue">仅问题账号</option>
            <option value="risk">风控标记</option>
            <option value="restricted">仅受限账号</option>
            <option value="allow">测试中账号</option>
            <option value="restrict">疑似限制</option>
            <option value="games">有对局</option>
            <option value="nogames">无对局</option>
            <option value="today">今日活跃</option>
          </select>
          <select
            name="sort"
            defaultValue={one(sp.sort, "games") || "games"}
            className="h-9 rounded-md border bg-background px-2 text-sm"
          >
            <option value="games">对局数</option>
            <option value="winrate">胜率</option>
            <option value="wins">胜场</option>
            <option value="abnormal">异常数</option>
            <option value="reject">匹配被拒</option>
            <option value="disconnect">断线数</option>
            <option value="last">最近活跃</option>
            <option value="version">版本</option>
            <option value="uid">UID</option>
          </select>
          <select
            name="order"
            defaultValue={one(sp.order, "desc") || "desc"}
            className="h-9 rounded-md border bg-background px-2 text-sm"
          >
            <option value="desc">降序</option>
            <option value="asc">升序</option>
          </select>
          <select
            name="per_page"
            defaultValue={one(sp.per_page, "20") || "20"}
            className="h-9 rounded-md border bg-background px-2 text-sm"
          >
            <option value="10">10/页</option>
            <option value="20">20/页</option>
            <option value="50">50/页</option>
            <option value="100">100/页</option>
          </select>
          <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90">
            筛选 / 排序
          </button>
          <Link
            href="/accounts"
            className="inline-flex h-9 items-center rounded-md border bg-background px-3 text-sm hover:bg-muted"
          >
            重置
          </Link>
        </form>

        <form
          id="batchform"
          action={batchTagAction}
          className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3"
        >
          <span className="text-xs font-medium text-muted-foreground">
            批量操作（勾选账号）
          </span>
          <select
            name="tag"
            className="h-9 rounded-md border bg-background px-2 text-sm"
          >
            {TAGS.map((t) => (
              <option key={t || "none"} value={t}>
                {t || "无标签（清除）"}
              </option>
            ))}
          </select>
          <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90">
            批量设置标签
          </button>
          <span className="text-xs text-muted-foreground">不影响备注</span>
        </form>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="w-8 px-3 py-2.5">
                    <SelectAllCheckbox formId="batchform" />
                  </th>
                  <th className="px-4 py-2.5 font-medium">UID</th>
                  <th className="px-3 py-2.5 font-medium">版本</th>
                  <th className="px-3 py-2.5 text-right font-medium">对局</th>
                  <th className="px-3 py-2.5 text-right font-medium">胜</th>
                  <th className="px-3 py-2.5 text-right font-medium">负</th>
                  <th className="px-3 py-2.5 text-right font-medium">胜率</th>
                  <th className="px-3 py-2.5 text-right font-medium">异常</th>
                  <th className="px-3 py-2.5 text-right font-medium">被拒</th>
                  <th className="px-3 py-2.5 text-right font-medium">断线</th>
                  <th className="px-3 py-2.5 font-medium">模式</th>
                  <th className="px-3 py-2.5 text-right font-medium">最近</th>
                  <th className="px-3 py-2.5 font-medium">标签/备注</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((a) => (
                  <tr key={a.uid} className="border-t hover:bg-muted/30">
                    <td className="px-3 py-2.5">
                      <input
                        type="checkbox"
                        form="batchform"
                        name="uid"
                        value={a.uid}
                        aria-label={`选择 ${a.uid}`}
                      />
                    </td>
                    <td className="px-4 py-2.5">
                      <Link
                        href={`/accounts/${a.uid}`}
                        className="font-medium text-primary hover:underline"
                      >
                        {a.uid}
                      </Link>
                      {a.risk_level === "allow" && (
                        <span
                          title={(a.risk_reasons || []).join("；")}
                          className="ml-2 whitespace-nowrap rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] font-medium text-sky-600 dark:text-sky-400"
                        >
                          🧪 测试中
                        </span>
                      )}
                      {a.risk_level === "restricted" && (
                        <span
                          title={(a.risk_reasons || []).join("；")}
                          className="ml-2 whitespace-nowrap rounded bg-rose-500/10 px-1.5 py-0.5 text-[10px] font-medium text-rose-600 dark:text-rose-400"
                        >
                          ⛔ 受限
                        </span>
                      )}
                      {a.risk_level === "watch" && (
                        <span
                          title={(a.risk_reasons || []).join("；")}
                          className="ml-2 whitespace-nowrap rounded bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-medium text-amber-600 dark:text-amber-400"
                        >
                          👁 关注
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-muted-foreground">{a.version}</td>
                    <td className="px-3 py-2.5 text-right">{a.games}</td>
                    <td className="px-3 py-2.5 text-right text-emerald-600 dark:text-emerald-400">
                      {a.wins}
                    </td>
                    <td className="px-3 py-2.5 text-right text-rose-600 dark:text-rose-400">
                      {a.losses}
                    </td>
                    <td className="px-3 py-2.5 text-right">{a.winrate}%</td>
                    <td className="px-3 py-2.5 text-right">{a.abnormal}</td>
                    <td className="px-3 py-2.5 text-right">{a.match_reject}</td>
                    <td className="px-3 py-2.5 text-right">{a.disconnect}</td>
                    <td className="max-w-[170px] truncate px-3 py-2.5 text-xs text-muted-foreground">
                      {Object.entries(a.modes || {})
                        .map(([k, v]) => `${k}×${v}`)
                        .join(" ") || "-"}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-right text-xs text-muted-foreground">
                      {a.last}
                    </td>
                    <td className="px-3 py-2.5">
                      <form
                        action={saveAccountNoteAction}
                        className="flex items-center gap-1.5"
                      >
                        <input type="hidden" name="uid" value={a.uid} />
                        <select
                          name="tag"
                          defaultValue={a.tag}
                          className="h-8 w-24 rounded-md border bg-background px-1.5 text-xs"
                        >
                          {TAGS.map((t) => (
                            <option key={t || "none"} value={t}>
                              {t || "无标签"}
                            </option>
                          ))}
                        </select>
                        <input
                          name="note"
                          defaultValue={a.note}
                          placeholder="备注"
                          className="h-8 w-24 rounded-md border bg-background px-2 text-xs"
                        />
                        <button className="h-8 rounded-md border bg-background px-2 text-xs font-medium hover:bg-muted">
                          保存
                        </button>
                      </form>
                    </td>
                  </tr>
                ))}
                {data.rows.length === 0 && (
                  <tr>
                    <td colSpan={13} className="px-4 py-12 text-center text-muted-foreground">
                      没有符合条件的账号
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="flex items-center justify-center gap-2">
          {data.page > 1 && (
            <Link
              href={pageLink(data.page - 1)}
              className="inline-flex h-8 items-center rounded-md border bg-background px-3 text-xs hover:bg-muted"
            >
              上一页
            </Link>
          )}
          <span className="text-xs text-muted-foreground">
            {data.page} / {data.pages}
          </span>
          {data.page < data.pages && (
            <Link
              href={pageLink(data.page + 1)}
              className="inline-flex h-8 items-center rounded-md border bg-background px-3 text-xs hover:bg-muted"
            >
              下一页
            </Link>
          )}
        </div>
      </div>
    </AppShell>
  );
}
