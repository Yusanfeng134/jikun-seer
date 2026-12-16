import { AppShell } from "@/components/dashboard/app-shell";
import { ADMIN_API, getBackup, getOverview } from "@/lib/admin-api";
import { restoreBackupAction } from "@/app/actions";
import { Download } from "lucide-react";

export const dynamic = "force-dynamic";

export default async function BackupPage() {
  const [b, ov] = await Promise.all([getBackup(), getOverview()]);
  return (
    <AppShell active="backup" title="数据备份" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[900px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">数据备份 / 恢复</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            配置、标签备注、分销/风控、解析缓存
          </p>
        </div>
        <div className="rounded-xl border bg-card p-6">
          <a
            href={`${ADMIN_API}/export?type=backup`}
            className="inline-flex h-10 items-center gap-2 rounded-md bg-primary px-5 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            <Download className="size-4" /> 下载备份 zip
          </a>
          <p className="mt-3 text-xs text-muted-foreground">
            日志 zip 文件不打包，可单独在磁盘备份。恢复操作会覆盖当前配置，请确认后再执行。
          </p>
          <p className="mt-2 text-xs text-muted-foreground">
            最近恢复：{b.last_restore || "-"}
          </p>
          <div className="mt-5 rounded-lg border p-4">
            <div className="text-sm font-medium">从备份恢复</div>
            <p className="mt-1 text-xs text-muted-foreground">
              上传之前下载的备份 zip；会覆盖配置与解析缓存，请确认后再操作。
            </p>
            <form action={restoreBackupAction} className="mt-3 flex flex-wrap items-center gap-2">
              <input
                type="file"
                name="file"
                accept=".zip"
                required
                className="text-xs"
              />
              <button className="h-9 rounded-md border border-rose-500/40 px-4 text-sm font-medium text-rose-600 hover:bg-rose-500/10 dark:text-rose-400">
                上传并恢复
              </button>
            </form>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
