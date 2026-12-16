import { AppShell } from "@/components/dashboard/app-shell";
import { getErrors, getOverview } from "@/lib/admin-api";

export const dynamic = "force-dynamic";

export default async function ErrorsPage() {
  const [er, ov] = await Promise.all([getErrors(), getOverview()]);
  return (
    <AppShell active="errors" title="错误" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">错误日志</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            从本地日志包中提取的错误/失败行（去重后 {er.total} 条，显示最近{" "}
            {er.rows.length} 条）
          </p>
        </div>
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">日志包</th>
                  <th className="px-3 py-2.5 font-medium">错误行</th>
                </tr>
              </thead>
              <tbody>
                {er.rows.map((r, i) => (
                  <tr key={i} className="border-t">
                    <td className="max-w-[280px] truncate px-4 py-2.5 font-mono text-xs text-muted-foreground">
                      {r.file}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-xs">{r.line}</td>
                  </tr>
                ))}
                {er.rows.length === 0 && (
                  <tr>
                    <td colSpan={2} className="px-4 py-12 text-center text-muted-foreground">
                      暂无错误行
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
