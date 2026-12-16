"use client";

import Link from "next/link";
import {
  LayoutDashboard,
  Users,
  BarChart3,
  HandCoins,
  FlaskConical,
  Layers,
  FileText,
  MessageSquare,
  AlertTriangle,
  Bug,
  BookOpen,
  Bot,
  ShieldAlert,
  GitCompare,
  Rocket,
  ExternalLink,
  Settings,
  UserCog,
  ClipboardList,
  DatabaseBackup,
  LifeBuoy,
  Monitor,
  Snowflake,
} from "lucide-react";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@/components/ui/sidebar";
import { NavPending } from "@/components/nav-pending";
import { cn } from "@/lib/utils";

type NavItem = {
  key?: string;
  title: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  external?: boolean;
};

const sections: { label: string; items: NavItem[] }[] = [
  {
    label: "数据看板",
    items: [
      { key: "overview", title: "概览", href: "/", icon: LayoutDashboard },
      { key: "accounts", title: "账号", href: "/accounts", icon: Users },
      { key: "metrics", title: "数据指标", href: "/metrics", icon: BarChart3 },
      { key: "dist", title: "分销", href: "/dist", icon: HandCoins },
    ],
  },
  {
    label: "运营",
    items: [
      { key: "board", title: "测试看板", href: "/board", icon: FlaskConical },
      { key: "batch", title: "测试批次", href: "/batch", icon: Layers },
      { key: "logs", title: "日志文件", href: "/logs", icon: FileText },
      { key: "feedback", title: "反馈登记", href: "/feedback", icon: MessageSquare },
    ],
  },
  {
    label: "质量监控",
    items: [
      { key: "events", title: "异常", href: "/events", icon: AlertTriangle },
      { key: "errors", title: "错误", href: "/errors", icon: Bug },
      { key: "knowledge", title: "知识库", href: "/knowledge", icon: BookOpen },
      { key: "ai", title: "AI 决策", href: "/ai", icon: Bot },
      { key: "risk", title: "风控", href: "/risk", icon: ShieldAlert },
      { key: "environments", title: "环境登记", href: "/environments", icon: Monitor },
      { key: "cooldowns", title: "冷却管理", href: "/cooldowns", icon: Snowflake },
    ],
  },
  {
    label: "系统",
    items: [
      { key: "config", title: "配置", href: "/config", icon: Settings },
      { key: "users", title: "账号权限", href: "/users", icon: UserCog },
      { key: "ops", title: "操作日志", href: "/ops", icon: ClipboardList },
      { key: "backup", title: "数据备份", href: "/backup", icon: DatabaseBackup },
      { key: "guide", title: "更新排查", href: "/guide", icon: LifeBuoy },
    ],
  },
  {
    label: "发布运维",
    items: [
      { key: "versions", title: "版本对比", href: "/versions", icon: GitCompare },
      { key: "release", title: "发布管理", href: "/release", icon: Rocket },
    ],
  },
];

export function DashboardSidebar({
  active = "overview",
  ...props
}: React.ComponentProps<typeof Sidebar> & { active?: string }) {
  return (
    <Sidebar collapsible="offcanvas" className="!border-r-0" {...props}>
      <SidebarHeader className="px-4 py-4">
        <div className="flex items-center gap-2.5">
          <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <span className="text-sm font-bold">鸡</span>
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold text-sidebar-foreground">
              鸡坤PVP助手
            </div>
            <div className="truncate text-[11px] text-muted-foreground">
              赛尔号巅峰管理后台
            </div>
          </div>
        </div>
      </SidebarHeader>

      <SidebarContent className="px-2">
        {sections.map((section) => (
          <SidebarGroup key={section.label} className="p-0 pb-2">
            <SidebarGroupLabel className="px-2 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              {section.label}
            </SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {section.items.map((item) => {
                  const isActive = !!item.key && item.key === active;
                  const className = "h-9";
                  const inner = (
                    <>
                      <item.icon
                        className={cn(
                          "size-4 shrink-0",
                          isActive ? "text-primary" : "text-muted-foreground"
                        )}
                      />
                      <span className="text-sm">{item.title}</span>
                      {!item.external && <NavPending />}
                      {item.external && (
                        <ExternalLink className="ml-auto size-3 text-muted-foreground/60" />
                      )}
                    </>
                  );
                  return (
                    <SidebarMenuItem key={item.title}>
                      <SidebarMenuButton
                        asChild
                        isActive={isActive}
                        className={className}
                      >
                        {item.external ? (
                          <a href={item.href}>{inner}</a>
                        ) : (
                          <Link href={item.href}>{inner}</Link>
                        )}
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  );
                })}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        ))}
      </SidebarContent>

      <SidebarFooter className="px-3 pb-3">
        <div className="rounded-lg border bg-background p-3 text-xs text-muted-foreground">
          <div className="font-medium text-foreground">鸡坤PVP助手</div>
          <div className="mt-1 leading-relaxed">
            统一管理后台 · Next.js + API
          </div>
        </div>
      </SidebarFooter>
    </Sidebar>
  );
}
