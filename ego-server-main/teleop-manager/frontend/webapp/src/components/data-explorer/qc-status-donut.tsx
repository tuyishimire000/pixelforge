// Donut chart showing QC status breakdown.

import { PieChart, Pie, Cell, ResponsiveContainer } from "recharts";
import { QC_STATUS_COLORS } from "@/lib/chart-utils";

interface QcStatusDonutProps {
  counts: Record<string, number>;
}

export function QcStatusDonut({ counts }: QcStatusDonutProps) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (total === 0) return null;

  const data = Object.entries(counts)
    .filter(([, count]) => count > 0)
    .map(([status, count]) => ({
      name: status,
      value: count,
      fill: QC_STATUS_COLORS[status] ?? "#8e8e93",
    }));

  return (
    <div className="flex flex-col items-center gap-2">
      <ResponsiveContainer width="100%" height={160}>
        <PieChart>
          <Pie
            data={data}
            cx="50%"
            cy="50%"
            innerRadius={40}
            outerRadius={65}
            paddingAngle={2}
            dataKey="value"
            isAnimationActive={false}
            stroke="none"
          >
            {data.map((entry) => (
              <Cell key={entry.name} fill={entry.fill} />
            ))}
          </Pie>
        </PieChart>
      </ResponsiveContainer>
      <div className="flex flex-wrap justify-center gap-x-3 gap-y-1">
        {data.map((entry) => (
          <div key={entry.name} className="flex items-center gap-1.5 text-[10px]">
            <span
              className="inline-block size-2 rounded-full shrink-0"
              style={{ backgroundColor: entry.fill }}
            />
            <span className="text-muted-foreground capitalize">
              {entry.name.replace("_", " ")}
            </span>
            <span className="font-mono tabular-nums text-foreground">
              {entry.value}
            </span>
            <span className="text-muted-foreground">
              ({((entry.value / total) * 100).toFixed(0)}%)
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
