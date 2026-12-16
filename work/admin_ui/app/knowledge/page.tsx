import { AppShell } from "@/components/dashboard/app-shell";
import { getKnowledge, getOverview } from "@/lib/admin-api";
import { Search } from "lucide-react";

export const dynamic = "force-dynamic";

export default async function KnowledgePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const qRaw = sp.q;
  const q = (Array.isArray(qRaw) ? qRaw[0] : qRaw) || "";
  const [kb, ov] = await Promise.all([getKnowledge(q), getOverview()]);
  const skill = kb.skills || {};
  const speed = kb.speed || { rows: [] };
  const risk = kb.risk || { entries: [] };
  return (
    <AppShell active="knowledge" title="知识库" lastSync={ov.last_sync}>
      <div className="mx-auto w-full max-w-[1500px] space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">知识库</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            技能效果库 / 速度线 / 风控知识库沉淀
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[
            { k: "技能", v: skill.moves ?? "-", h: "技能总数" },
            { k: "效果", v: skill.effects ?? "-", h: "效果条数" },
            { k: "已打标签", v: skill.tagged ?? "-", h: "技能标签" },
            { k: "速度样本", v: speed.total ?? 0, h: "对手速度观测" },
          ].map((it) => (
            <div key={it.k} className="rounded-xl border bg-card p-4">
              <div className="text-xs text-muted-foreground">{it.h}</div>
              <div className="mt-1 text-2xl font-semibold">{String(it.v)}</div>
              <div className="text-[11px] text-muted-foreground">{it.k}</div>
            </div>
          ))}
        </div>

        <div className="rounded-xl border bg-card">
          <div className="flex flex-col gap-2 border-b px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <h3 className="text-sm font-medium">技能查询</h3>
            <form method="get" action="/knowledge" className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                <input
                  name="q"
                  defaultValue={q}
                  placeholder="技能名 / 技能ID"
                  className="h-9 w-52 rounded-md border bg-background pl-8 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring"
                />
              </div>
              <button className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground">
                查询
              </button>
            </form>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2.5 font-medium">ID</th>
                  <th className="px-3 py-2.5 font-medium">名称</th>
                  <th className="px-3 py-2.5 text-right font-medium">威力</th>
                  <th className="px-3 py-2.5 font-medium">属性/类别</th>
                  <th className="px-3 py-2.5 text-right font-medium">先制</th>
                  <th className="px-3 py-2.5 font-medium">标签</th>
                  <th className="px-3 py-2.5 font-medium">效果</th>
                </tr>
              </thead>
              <tbody>
                {kb.search.map((r) => (
                  <tr key={r.id} className="border-t">
                    <td className="px-4 py-2.5 font-mono text-xs">{r.id}</td>
                    <td className="px-3 py-2.5 font-medium">{r.name}</td>
                    <td className="px-3 py-2.5 text-right">{r.power}</td>
                    <td className="px-3 py-2.5 text-xs text-muted-foreground">
                      {r.type_name} / {r.category_name}
                    </td>
                    <td className="px-3 py-2.5 text-right">{r.priority}</td>
                    <td className="px-3 py-2.5 text-xs">{r.tags.join("、")}</td>
                    <td className="max-w-[300px] truncate px-3 py-2.5 text-xs text-muted-foreground">
                      {r.effects}
                    </td>
                  </tr>
                ))}
                {q && kb.search.length === 0 && (
                  <tr>
                    <td colSpan={7} className="px-4 py-10 text-center text-muted-foreground">
                      没有匹配的技能
                    </td>
                  </tr>
                )}
                {!q && (
                  <tr>
                    <td colSpan={7} className="px-4 py-8 text-center text-muted-foreground">
                      输入技能名或 ID 查询
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="flex items-center justify-between border-b px-4 py-3">
              <h3 className="text-sm font-medium">风控知识库</h3>
              <span className="text-xs text-muted-foreground">
                共 {risk.entries.length} 条 · {String(risk.updated || "-")}
              </span>
            </div>
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">日期</th>
                    <th className="px-3 py-2 font-medium">版本</th>
                    <th className="px-3 py-2 font-medium">现象</th>
                    <th className="px-3 py-2 font-medium">处理</th>
                  </tr>
                </thead>
                <tbody>
                  {risk.entries.map((e, i) => (
                    <tr key={i} className="border-t">
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-muted-foreground">
                        {String(e.date || "-")}
                      </td>
                      <td className="px-3 py-2 text-xs">{String(e.version || "-")}</td>
                      <td className="max-w-[260px] px-3 py-2 text-xs">
                        {String(e.symptom || "")}
                      </td>
                      <td className="max-w-[220px] px-3 py-2 text-xs text-muted-foreground">
                        {String(e.fix || "-")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-4 py-3 text-sm font-medium">
              速度线（对手物种观测，样本 {speed.total ?? 0}）
            </div>
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">物种</th>
                    <th className="px-3 py-2 text-right font-medium">基础速度</th>
                    <th className="px-3 py-2 text-right font-medium">下限</th>
                    <th className="px-3 py-2 text-right font-medium">上限</th>
                    <th className="px-3 py-2 text-right font-medium">样本</th>
                  </tr>
                </thead>
                <tbody>
                  {speed.rows.map((r) => (
                    <tr key={r.id} className="border-t">
                      <td className="px-3 py-2">
                        {r.name}
                        <span className="ml-1 text-xs text-muted-foreground">#{r.id}</span>
                      </td>
                      <td className="px-3 py-2 text-right">{r.base}</td>
                      <td className="px-3 py-2 text-right">{r.lo ?? "?"}</td>
                      <td className="px-3 py-2 text-right">{r.hi ?? "?"}</td>
                      <td className="px-3 py-2 text-right">{r.n}</td>
                    </tr>
                  ))}
                  {speed.rows.length === 0 && (
                    <tr>
                      <td colSpan={5} className="px-3 py-10 text-center text-muted-foreground">
                        暂无可展示的速度观测
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
