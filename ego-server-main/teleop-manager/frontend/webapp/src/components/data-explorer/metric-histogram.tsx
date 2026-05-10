// Compact histogram chart for a single metric distribution.

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  Cell,
} from "recharts";
import { Card } from "@/components/ui/card";
import { RECHARTS_TOOLTIP_STYLE, RECHARTS_TOOLTIP_WRAPPER, RECHARTS_AXIS_TICK, RECHARTS_GRID_STYLE } from "@/lib/chart-utils";

interface MetricHistogramProps {
  title: string;
  histogram: Array<{ bin_start: number; bin_end: number; count: number }>;
  mean: number;
  p5: number;
  p95: number;
  unit?: string;
  height?: number;
}

export function MetricHistogram({
  title,
  histogram,
  mean,
  p5,
  p95,
  unit,
  height = 160,
}: MetricHistogramProps) {
  if (!histogram || histogram.length === 0) return null;

  const chartData = histogram.map((bin) => ({
    label: ((bin.bin_start + bin.bin_end) / 2).toFixed(2),
    bin_start: bin.bin_start,
    bin_end: bin.bin_end,
    count: bin.count,
  }));

  return (
    <Card className="p-3 space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-muted-foreground truncate">
          {title}
        </h4>
        <span className="text-[9px] text-muted-foreground tabular-nums font-mono shrink-0">
          mean: {mean.toFixed(2)}{unit ? ` ${unit}` : ""}
        </span>
      </div>

      <ResponsiveContainer width="100%" height={height}>
        <BarChart
          data={chartData}
          margin={{ top: 4, right: 4, bottom: 4, left: 0 }}
        >
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
          <XAxis
            dataKey="label"
            tick={RECHARTS_AXIS_TICK}
            interval="preserveStartEnd"
          />
          <YAxis tick={RECHARTS_AXIS_TICK} width={30} allowDecimals={false} />
          <RechartsTooltip
            contentStyle={RECHARTS_TOOLTIP_STYLE}
            wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
            cursor={{ fill: "var(--muted)", opacity: 0.3 }}
            labelFormatter={(_, payload) => {
              if (payload?.[0]?.payload) {
                const p = payload[0].payload;
                return `${Number(p.bin_start).toFixed(2)} - ${Number(p.bin_end).toFixed(2)}`;
              }
              return "";
            }}
          />
          <ReferenceLine
            x={chartData.reduce((closest, d) =>
              Math.abs(Number(d.label) - mean) < Math.abs(Number(closest.label) - mean)
                ? d
                : closest,
            ).label}
            stroke="#ef4444"
            strokeDasharray="4 2"
            strokeWidth={1.5}
          />
          <Bar dataKey="count" isAnimationActive={false} radius={[2, 2, 0, 0]}>
            {chartData.map((entry) => {
              const mid = (entry.bin_start + entry.bin_end) / 2;
              const inRange = mid >= p5 && mid <= p95;
              return (
                <Cell
                  key={entry.label}
                  fill={inRange ? "#3b82f6" : "#f97316"}
                  fillOpacity={0.8}
                />
              );
            })}
          </Bar>
        </BarChart>
      </ResponsiveContainer>

      <div className="flex justify-between text-[9px] text-muted-foreground font-mono tabular-nums px-1">
        <span>p5: {p5.toFixed(2)}</span>
        <span>p95: {p95.toFixed(2)}</span>
      </div>
    </Card>
  );
}
