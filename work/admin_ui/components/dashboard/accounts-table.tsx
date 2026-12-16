import Link from "next/link";
import type { AccountRow } from "@/lib/admin-api";

export function AccountsTable({
  rows,
  compact = false,
}: {
  rows: AccountRow[];
  compact?: boolean;
}) {
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between border-b px-4 py-3">
        <h3 className="text-sm font-medium">账号对局</h3>
        <Link
          href="/accounts"
          className="text-xs font-medium text-primary hover:underline"
        >
          查看全部账号
        </Link>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-4 py-2.5 font-medium">UID</th>
              <th className="px-3 py-2.5 font-medium">版本</th>
              <th className="px-3 py-2.5 text-right font-medium">对局</th>
              <th className="px-3 py-2.5 text-right font-medium">胜率</th>
              <th className="px-3 py-2.5 text-right font-medium">异常</th>
              <th className="px-3 py-2.5 text-right font-medium">被拒</th>
              {!compact && (
                <th className="px-3 py-2.5 font-medium">模式</th>
              )}
              <th className="px-3 py-2.5 text-right font-medium">最近</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr>
                <td
                  colSpan={compact ? 7 : 8}
                  className="px-4 py-10 text-center text-muted-foreground"
                >
                  暂无账号数据
                </td>
              </tr>
            )}
            {rows.map((a) => (
              <tr key={a.uid} className="border-t hover:bg-muted/30">
                <td className="px-4 py-2.5">
                  <Link
                    href={`/accounts/${a.uid}`}
                    className="font-medium text-primary hover:underline"
                  >
                    {a.uid}
                  </Link>
                  {a.match_reject >= 5 && (
                    <span className="ml-2 rounded bg-rose-500/10 px-1.5 py-0.5 text-[10px] font-medium text-rose-600 dark:text-rose-400">
                      疑似限制
                    </span>
                  )}
                </td>
                <td className="px-3 py-2.5 text-muted-foreground">{a.version}</td>
                <td className="px-3 py-2.5 text-right">{a.games}</td>
                <td className="px-3 py-2.5 text-right">
                  <span
                    className={
                      a.winrate >= 50
                        ? "font-medium text-emerald-600 dark:text-emerald-400"
                        : "text-muted-foreground"
                    }
                  >
                    {a.winrate}%
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right text-amber-600 dark:text-amber-400">
                  {a.abnormal}
                </td>
                <td className="px-3 py-2.5 text-right text-rose-600 dark:text-rose-400">
                  {a.match_reject}
                </td>
                {!compact && (
                  <td className="max-w-[160px] truncate px-3 py-2.5 text-xs text-muted-foreground">
                    {Object.entries(a.modes || {})
                      .map(([k, v]) => `${k}×${v}`)
                      .join(" ") || "-"}
                  </td>
                )}
                <td className="whitespace-nowrap px-3 py-2.5 text-right text-xs text-muted-foreground">
                  {a.last}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
