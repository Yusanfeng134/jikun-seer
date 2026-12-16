"use client";

import { useEffect } from "react";
import { RefreshCw, ServerCrash } from "lucide-react";

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <div className="flex min-h-svh items-center justify-center bg-muted/30 p-6">
      <div className="w-full max-w-md rounded-xl border bg-card p-8 text-center shadow-sm">
        <ServerCrash className="mx-auto size-10 text-rose-500" />
        <h1 className="mt-3 text-lg font-semibold">页面加载失败</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          请确认管理后台 API 服务（127.0.0.1:8765）正在运行，然后重试。
        </p>
        <button
          onClick={reset}
          className="mx-auto mt-5 inline-flex h-9 items-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
        >
          <RefreshCw className="size-4" /> 重试
        </button>
      </div>
    </div>
  );
}
