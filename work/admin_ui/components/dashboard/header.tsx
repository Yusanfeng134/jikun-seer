"use client";

import { Button } from "@/components/ui/button";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { ThemeToggle } from "@/components/theme-toggle";
import { RefreshCw } from "lucide-react";
import { syncNowAction } from "@/app/actions";

export function DashboardHeader({
  title,
  lastSync,
}: {
  title: string;
  lastSync?: string;
}) {
  return (
    <header className="sticky top-0 z-10 flex w-full shrink-0 items-center justify-between gap-4 border-b bg-card px-4 py-3 sm:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <SidebarTrigger className="-ml-2" />
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold">{title}</div>
          <div className="truncate text-[11px] text-muted-foreground">
            鸡坤PVP助手 · 管理后台
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <span className="hidden text-xs text-muted-foreground sm:inline">
          自动同步 · 最近 {lastSync || "-"}
        </span>
        <form action={syncNowAction}>
          <Button type="submit" variant="outline" size="sm" className="h-8 gap-1.5">
            <RefreshCw className="size-3.5" />
            <span className="hidden sm:inline">立即同步</span>
          </Button>
        </form>
        <ThemeToggle />
      </div>
    </header>
  );
}
