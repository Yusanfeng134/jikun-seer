import { SidebarProvider } from "@/components/ui/sidebar";
import { DashboardSidebar } from "./sidebar";
import { DashboardHeader } from "./header";
import { Flash } from "@/components/flash";
import { AutoRefresh } from "@/components/auto-refresh";

export async function AppShell({
  active,
  title,
  lastSync,
  children,
}: {
  active?: string;
  title: string;
  lastSync?: string;
  children: React.ReactNode;
}) {
  return (
    <SidebarProvider className="bg-sidebar">
      <DashboardSidebar active={active} />
      <div className="h-svh w-full overflow-hidden lg:p-2">
        <div className="flex h-full w-full flex-col overflow-hidden bg-background lg:rounded-md lg:border">
          <DashboardHeader title={title} lastSync={lastSync} />
          <main className="w-full flex-1 overflow-auto p-4">
            <AutoRefresh intervalMs={30000} />
            <Flash />
            {children}
          </main>
        </div>
      </div>
    </SidebarProvider>
  );
}
