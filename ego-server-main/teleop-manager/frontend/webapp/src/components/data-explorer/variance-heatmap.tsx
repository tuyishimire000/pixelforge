// Per-dimension variance bar chart (simpler and more readable than a heatmap).

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
  Cell,
} from "recharts";
import { Card } from "@/components/ui/card";
import { RECHARTS_TOOLTIP_STYLE, RECHARTS_TOOLTIP_WRAPPER, RECHARTS_AXIS_TICK, RECHARTS_GRID_STYLE } from "@/lib/chart-utils";

interface VarianceHeatmapProps {
  title: string;
  data: Array<{ dimension_index: number; mean_variance: number }>;
}

function varianceToColor(value: number, maxValue: number): string {
  if (maxValue === 0) return "#3b82f6";
  const ratio = Math.min(value / maxValue, 1);
  // Gradient from blue (low) to orange (high)
  if (ratio < 0.5) {
    const t = ratio * 2;
    const r = Math.round(59 + (249 - 59) * t);
    const g = Math.round(130 + (115 - 130) * t);
    const b = Math.round(246 + (22 - 246) * t);
    return `rgb(${r}, ${g}, ${b})`;
  }
  const t = (ratio - 0.5) * 2;
  const r = Math.round(249 + (239 - 249) * t);
  const g = Math.round(115 + (68 - 115) * t);
  const b = Math.round(22 + (68 - 22) * t);
  return `rgb(${r}, ${g}, ${b})`;
}

export function VarianceHeatmap({ title, data }: VarianceHeatmapProps) {
  if (!data || data.length === 0) return null;

  const maxVariance = Math.max(...data.map((d) => d.mean_variance));

  const chartData = data.map((d) => ({
    name: `d${d.dimension_index}`,
    variance: d.mean_variance,
    dimension_index: d.dimension_index,
  }));

  return (
    <Card className="p-3 space-y-2">
      <h4 className="text-xs font-medium text-muted-foreground truncate">
        {title}
      </h4>

      <ResponsiveContainer width="100%" height={Math.max(140, data.length * 22 + 40)}>
        <BarChart
          data={chartData}
          layout="vertical"
          margin={{ top: 4, right: 8, bottom: 4, left: 8 }}
        >
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} horizontal={false} {...RECHARTS_GRID_STYLE} />
          <XAxis
            type="number"
            tick={RECHARTS_AXIS_TICK}
          />
          <YAxis
            dataKey="name"
            type="category"
            tick={RECHARTS_AXIS_TICK}
            width={30}
          />
          <RechartsTooltip
            contentStyle={RECHARTS_TOOLTIP_STYLE}
            wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
            cursor={{ fill: "var(--muted)", opacity: 0.3 }}
            formatter={(value) => Number(value).toFixed(4)}
          />
          <Bar dataKey="variance" isAnimationActive={false} radius={[0, 2, 2, 0]}>
            {chartData.map((entry) => (
              <Cell
                key={entry.name}
                fill={varianceToColor(entry.variance, maxVariance)}
                fillOpacity={0.85}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </Card>
  );
}
