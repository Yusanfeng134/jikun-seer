import {
  FileBox,
  Users,
  Swords,
  Target,
  AlertTriangle,
  ShieldX,
} from "lucide-react";
import type { OverviewStats } from "@/lib/admin-api";

export function StatsCards({ stats }: { stats: OverviewStats }) {
  const items = [
    {
      title: "日志包",
      value: stats.files,
      hint: "已同步",
      icon: FileBox,
      color: "text-blue-500",
    },
    {
      title: "账号数",
      value: stats.accounts,
      hint: `${stats.today_games} 局今日对局`,
      icon: Users,
      color: "text-violet-500",
    },
    {
      title: "对局数",
      value: stats.battles,
      hint: `胜 ${stats.wins} 局`,
      icon: Swords,
      color: "text-cyan-500",
    },
    {
      title: "胜率",
      value: `${stats.winrate}%`,
      hint: "全部对局",
      icon: Target,
      color: "text-emerald-500",
    },
    {
      title: "异常局",
      value: stats.abnormal,
      hint: "需关注",
      icon: AlertTriangle,
      color: "text-amber-500",
    },
    {
      title: "匹配被拒",
      value: stats.match_reject,
      hint: "累计",
      icon: ShieldX,
      color: "text-rose-500",
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
      {items.map((item) => (
        <div
          key={item.title}
          className="rounded-xl border border-border bg-card p-4"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="text-xs text-muted-foreground">{item.title}</p>
              <p className="mt-1 text-2xl font-semibold tracking-tight">
                {item.value}
              </p>
              <p className="mt-0.5 truncate text-[11px] text-muted-foreground">
                {item.hint}
              </p>
            </div>
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-muted">
              <item.icon className={`size-4 ${item.color}`} />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
