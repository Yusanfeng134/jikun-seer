import Link from "next/link";

export default function NotFound() {
  return (
    <div className="flex min-h-svh items-center justify-center bg-muted/30 p-6">
      <div className="w-full max-w-md rounded-xl border bg-card p-8 text-center shadow-sm">
        <div className="text-4xl font-semibold tracking-tight">404</div>
        <p className="mt-2 text-sm text-muted-foreground">
          页面不存在或已被移动
        </p>
        <Link
          href="/"
          className="mx-auto mt-5 inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
        >
          返回概览
        </Link>
      </div>
    </div>
  );
}
