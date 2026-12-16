import { AppShell } from "@/components/dashboard/app-shell";
import { getConfig, getOverview } from "@/lib/admin-api";
import { saveConfigAction } from "@/app/actions";

export const dynamic = "force-dynamic";

const FIELDS: { key: string; label: string; hint?: string; secret?: boolean }[] = [
  { key: "endpoint", label: "OSS Endpoint" },
  { key: "bucket", label: "Bucket" },
  { key: "ak_id", label: "AK ID", hint: "当前已脱敏，留空=保持不变" },
  { key: "ak_secret", label: "AK Secret", hint: "留空=保持不变", secret: true },
  { key: "port", label: "端口" },
  { key: "auto_sync_min", label: "自动同步(分钟)" },
  { key: "alert_sync_min", label: "同步告警(分钟)" },
  { key: "alert_reject", label: "匹配被拒告警阈值" },
  { key: "alert_abnormal_pct", label: "异常/场告警阈值" },
  { key: "alert_reject_pct", label: "匹配被拒/场阈值" },
  { key: "log_keep_days", label: "本地日志保留天数" },
  { key: "log_keep_count", label: "本地日志最多保留个数" },
  { key: "alert_webhook", label: "告警 Webhook" },
  { key: "alert_webhook_tpl", label: "Webhook 模板" },
  { key: "admin_token", label: "后台访问令牌", hint: "留空=保持不变", secret: true },
];

export default async function ConfigPage() {
  const [cfg, ov] = await Promise.all([getConfig(), getOverview()]);
  const c = cfg.config;
  return (
    <AppShell active="config" title="配置" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1100px] space-y-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">后台配置</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            OSS / 同步 / 告警参数（AK 已脱敏，留空表示保持不变）
          </p>
        </div>
        <form action={saveConfigAction} className="rounded-xl border bg-card p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {FIELDS.map((f) => (
              <label key={f.key} className="text-xs text-muted-foreground">
                {f.label}
                {f.hint && <span className="ml-1 text-[11px]">（{f.hint}）</span>}
                <input
                  name={f.key}
                  defaultValue={
                    f.key === "ak_id" || f.secret
                      ? ""
                      : String(c[f.key] ?? "")
                  }
                  type={f.secret ? "password" : "text"}
                  placeholder={
                    f.key === "ak_id"
                      ? String(c.ak_id || "留空保持不变")
                      : f.secret
                        ? "留空保持不变"
                        : ""
                  }
                  className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm text-foreground"
                />
              </label>
            ))}
          </div>
          <div className="mt-4 flex items-center gap-3">
            <button className="h-9 rounded-md bg-primary px-5 text-sm font-medium text-primary-foreground hover:bg-primary/90">
              保存配置
            </button>
            <span className="text-xs text-muted-foreground">
              AK 已配置：{String(c.ak_configured ? "是" : "否")} · 令牌：
              {String(c.admin_token_set ? "已设置" : "未设置")}
            </span>
          </div>
        </form>
      </div>
    </AppShell>
  );
}
