"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

/** 后台准实时刷新：默认每 30 秒重新拉取服务端数据。 */
export function AutoRefresh({ intervalMs = 30000 }: { intervalMs?: number }) {
  const router = useRouter();
  useEffect(() => {
    const timer = window.setInterval(() => {
      router.refresh();
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [router, intervalMs]);
  return null;
}
