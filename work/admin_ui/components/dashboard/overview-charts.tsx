import type { DailyPoint } from "@/lib/admin-api";

function Card({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between border-b px-4 py-3">
        <h3 className="text-sm font-medium">{title}</h3>
        {hint && <span className="text-[11px] text-muted-foreground">{hint}</span>}
      </div>
      <div className="p-4">{children}</div>
    </div>
  );
}

const W = 640;
const H = 220;
const PAD_L = 36;
const PAD_B = 24;
const PAD_T = 12;
const PAD_R = 22;

function GamesChart({ data }: { data: DailyPoint[] }) {
  const max = Math.max(...data.map((d) => d.games), 1);
  const innerW = W - PAD_L - PAD_R;
  const innerH = H - PAD_T - PAD_B;
  const step = innerW / Math.max(data.length, 1);
  const barW = Math.min(34, step * 0.5);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-[220px] w-full">
      {[0, 0.25, 0.5, 0.75, 1].map((t) => {
        const y = PAD_T + innerH * (1 - t);
        return (
          <g key={t}>
            <line
              x1={PAD_L}
              x2={W - PAD_R}
              y1={y}
              y2={y}
              stroke="var(--border)"
              strokeDasharray="3 3"
            />
            <text
              x={PAD_L - 6}
              y={y + 3}
              textAnchor="end"
              fontSize="10"
              fill="var(--muted-foreground)"
            >
              {Math.round(max * t)}
            </text>
          </g>
        );
      })}
      {data.map((d, i) => {
        const x = PAD_L + step * i + step / 2;
        const h = (d.games / max) * innerH;
        const hw = (d.wins / max) * innerH;
        return (
          <g key={d.date}>
            <rect
              x={x - barW / 2}
              y={PAD_T + innerH - h}
              width={barW}
              height={Math.max(h, 0)}
              rx={3}
              fill="#3b82f6"
              opacity={0.85}
            />
            <rect
              x={x - barW / 2}
              y={PAD_T + innerH - hw}
              width={barW}
              height={Math.max(hw, 0)}
              rx={3}
              fill="#10b981"
              opacity={0.9}
            />
            <text
              x={x}
              y={H - 8}
              textAnchor="middle"
              fontSize="10"
              fill="var(--muted-foreground)"
            >
              {d.date.slice(5)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function WinrateChart({ data }: { data: DailyPoint[] }) {
  const innerW = W - PAD_L - PAD_R;
  const innerH = H - PAD_T - PAD_B;
  const step = innerW / Math.max(data.length - 1, 1);
  const pts = data.map((d, i) => {
    const x = PAD_L + step * i;
    const y = PAD_T + innerH * (1 - d.winrate / 100);
    return { x, y, ...d };
  });
  const line = pts.map((p) => `${p.x},${p.y}`).join(" ");
  const area = `${PAD_L},${PAD_T + innerH} ${line} ${pts[pts.length - 1]?.x ?? PAD_L},${PAD_T + innerH}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-[220px] w-full">
      {[0, 0.25, 0.5, 0.75, 1].map((t) => {
        const y = PAD_T + innerH * (1 - t);
        return (
          <g key={t}>
            <line
              x1={PAD_L}
              x2={W - PAD_R}
              y1={y}
              y2={y}
              stroke="var(--border)"
              strokeDasharray="3 3"
            />
            <text
              x={PAD_L - 6}
              y={y + 3}
              textAnchor="end"
              fontSize="10"
              fill="var(--muted-foreground)"
            >
              {Math.round(100 * t)}%
            </text>
          </g>
        );
      })}
      <polygon points={area} fill="#6366f1" opacity={0.08} />
      <polyline
        points={line}
        fill="none"
        stroke="#6366f1"
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      {pts.map((p) => (
        <g key={p.date}>
          <circle cx={p.x} cy={p.y} r={3} fill="#6366f1" />
          <text
            x={p.x}
            y={H - 8}
            textAnchor="middle"
            fontSize="10"
            fill="var(--muted-foreground)"
          >
            {p.date.slice(5)}
          </text>
        </g>
      ))}
    </svg>
  );
}

export function OverviewCharts({ daily }: { daily: DailyPoint[] }) {
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Card title="每日对局" hint="最近 14 天">
        <GamesChart data={daily} />
      </Card>
      <Card title="每日胜率" hint="最近 14 天">
        <WinrateChart data={daily} />
      </Card>
    </div>
  );
}
