import { AppShell } from "@/components/dashboard/app-shell";
import { getOps, getOverview } from "@/lib/admin-api";

export const dynamic = "force-dynamic";

export default async function OpsPage() {
  const [ops, ov] = await Promise.all([getOps(), getOverview()]);
  return (
    <AppShell active="ops" title="操作日志" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1200px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">操作日志</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            最近 {ops.total} 条后台操作
          </p>
        </div>
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="max-h-[720px] overflow-auto p-4 font-mono text-xs leading-relaxed">
            {ops.lines.length === 0 ? (
              <div className="py-8 text-center text-muted-foreground">暂无操作日志</div>
            ) : (
              [...ops.lines].reverse().map((l, i) => (
                <div key={i} className="border-b py-1.5 text-muted-foreground last:border-0">
                  {l}
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </AppShell>
  );
}
