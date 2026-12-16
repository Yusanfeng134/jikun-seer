import { AppShell } from "@/components/dashboard/app-shell";
import { getOverview, getRelease } from "@/lib/admin-api";
import { releaseAction } from "@/app/actions";
import { ConfirmButton } from "@/components/confirm-button";
import { Rocket } from "lucide-react";

export const dynamic = "force-dynamic";

function fmtSize(n: number) {
  return n > 1024 * 1024
    ? `${(n / 1024 / 1024).toFixed(1)} MB`
    : `${Math.round(n / 1024)} KB`;
}

export default async function ReleasePage() {
  const [rel, ov] = await Promise.all([getRelease(), getOverview()]);
  const r = rel.release as Record<string, unknown>;
  return (
    <AppShell active="release" title="发版管理" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">发版管理</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            当前版本 v{rel.version || "-"} · 最新覆盖率{" "}
            {rel.coverage.pct}%（{rel.coverage.on_latest}/{rel.coverage.accounts}）
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-xl border bg-card">
            <div className="flex items-center gap-2 border-b px-4 py-3">
              <Rocket className="size-4 text-primary" />
              <h3 className="text-sm font-medium">当前发布</h3>
            </div>
            <table className="w-full text-sm">
              <tbody>
                {[
                  ["版本", String(r.version || "-")],
                  ["自动更新地址", String(r.update_url || "-")],
                  ["SHA256", String(r.sha256 || "-")],
                  ["蓝奏云", String(r.lanzou_url || "-")],
                  ["提取码", String(r.lanzou_pwd || "-")],
                  ["更新说明", String(r.notes || "-")],
                ].map(([k, v]) => (
                  <tr key={k} className="border-t">
                    <th className="w-32 px-4 py-2.5 text-left font-medium text-muted-foreground">
                      {k}
                    </th>
                    <td className="break-all px-4 py-2.5 text-xs">{v}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="rounded-xl border bg-card">
            <div className="border-b px-4 py-3 text-sm font-medium">版本覆盖率</div>
            <div className="p-4">
              <div className="mb-2 flex items-end justify-between">
                <span className="text-3xl font-semibold">{rel.coverage.pct}%</span>
                <span className="text-xs text-muted-foreground">
                  v{rel.coverage.latest || "-"}
                </span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full rounded-full bg-primary"
                  style={{ width: `${Math.min(rel.coverage.pct, 100)}%` }}
                />
              </div>
              <p className="mt-3 text-xs text-muted-foreground">
                共 {rel.coverage.accounts} 个账号，其中 {rel.coverage.on_latest} 个已更新
              </p>
            </div>
            <div className="border-t px-4 py-3 text-xs text-muted-foreground">
              校验/发布会写入 OSS 并更新 version.json，请确认后操作
            </div>
          </div>
        </div>

        <div className="rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">发布 / 校验更新包</div>
          <form
            action={releaseAction}
            className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2"
          >
            <label className="text-xs text-muted-foreground">
              版本号
              <input
                name="version"
                defaultValue={rel.version}
                className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm text-foreground"
              />
            </label>
            <label className="text-xs text-muted-foreground">
              更新说明
              <input
                name="notes"
                defaultValue={String(r.notes || "")}
                className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm text-foreground"
              />
            </label>
            <label className="text-xs text-muted-foreground sm:col-span-2">
              更新包路径（留空自动使用对应版本的 update.zip）
              <input
                name="zip_path"
                className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm text-foreground"
              />
            </label>
            <div className="flex gap-2 sm:col-span-2">
              <ConfirmButton
                name="action"
                value="validate"
                formAction={releaseAction}
                className="h-9 rounded-md border bg-background px-4 text-sm font-medium hover:bg-muted"
              >
                仅校验
              </ConfirmButton>
              <ConfirmButton
                name="action"
                value="publish"
                formAction={releaseAction}
                confirmText="确认校验并发布到 OSS？该操作会覆盖线上 version.json"
                className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90"
              >
                校验并发布
              </ConfirmButton>
              <span className="text-xs text-muted-foreground">
                发布前请确认更新包 SHA256 与版本号
              </span>
            </div>
          </form>
          {rel.last_publish && (rel.last_publish.msg || (rel.last_publish.checks && rel.last_publish.checks.length > 0)) && (
            <div className="border-t px-4 py-3 text-xs space-y-2">
              <div className={rel.last_publish.ok ? "font-medium text-emerald-600 dark:text-emerald-400" : "font-medium text-rose-600 dark:text-rose-400"}>
                最近校验/发布（{rel.last_publish.ts || "-"} · v{rel.last_publish.version || "-"}）：{rel.last_publish.msg || "-"}
              </div>
              {rel.last_publish.checks && rel.last_publish.checks.length > 0 && (
                <div className="grid grid-cols-1 gap-1 sm:grid-cols-2">
                  {rel.last_publish.checks.map(([name, ok, detail], idx) => (
                    <div key={idx} className="flex items-start gap-1.5 text-muted-foreground">
                      <span className={ok ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}>
                        {ok ? "✓" : "✗"}
                      </span>
                      <span className="font-medium text-foreground">{name}</span>
                      <span className="truncate">{detail}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="border-b px-4 py-3 text-sm font-medium">
            构建产物（dist）
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">文件</th>
                  <th className="px-3 py-2.5 text-right font-medium">大小</th>
                  <th className="px-3 py-2.5 text-right font-medium">修改时间</th>
                </tr>
              </thead>
              <tbody>
                {rel.dist_files.map((f) => (
                  <tr key={f.name} className="border-t">
                    <td className="px-4 py-2.5 font-mono text-xs">{f.name}</td>
                    <td className="px-3 py-2.5 text-right">{fmtSize(f.size)}</td>
                    <td className="px-3 py-2.5 text-right text-xs text-muted-foreground">
                      {f.mtime}
                    </td>
                  </tr>
                ))}
                {rel.dist_files.length === 0 && (
                  <tr>
                    <td colSpan={3} className="px-4 py-10 text-center text-muted-foreground">
                      dist 目录暂无构建产物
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
