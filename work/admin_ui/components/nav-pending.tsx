"use client";

import { useLinkStatus } from "next/link";

export function NavPending() {
  const { pending } = useLinkStatus();
  if (!pending) return null;
  return (
    <span
      className="ml-auto size-3 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-muted-foreground"
      aria-label="加载中"
    />
  );
}
