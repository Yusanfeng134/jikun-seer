import { AppShell } from "@/components/dashboard/app-shell";
import { getGuide, getOverview } from "@/lib/admin-api";

export const dynamic = "force-dynamic";

export default async function GuidePage() {
  const [g, ov] = await Promise.all([getGuide(), getOverview()]);
  return (
    <AppShell active="guide" title="更新排查" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1100px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">更新失败排查指引</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            可直接复制发群
          </p>
        </div>
        <div className="rounded-xl border bg-card p-4">
          <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed text-muted-foreground">
            {g.text}
          </pre>
        </div>
      </div>
    </AppShell>
  );
}
