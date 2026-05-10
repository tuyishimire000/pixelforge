// Autocorrelation line chart showing per-dimension correlation decay.

import { useMemo } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  ReferenceLine,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
} from "recharts";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { CHART_PALETTE, RECHARTS_TOOLTIP_STYLE, RECHARTS_TOOLTIP_WRAPPER, RECHARTS_AXIS_TICK, RECHARTS_GRID_STYLE } from "@/lib/chart-utils";

interface AutocorrelationChartProps {
  title: string;
  data: Array<{ dimension_index: number; lags: number[]; values: number[] }>;
  height?: number;
}

export function AutocorrelationChart({
  title,
  data,
  height = 200,
}: AutocorrelationChartProps) {
  if (!data || data.length === 0) return null;

  // Build chart data: each row keyed by lag, with one column per dimension
  const chartData = useMemo(() => {
    const maxLag = Math.max(...data.map((d) => d.lags.length));
    const rows: Array<Record<string, number>> = [];
    for (let i = 0; i < maxLag; i++) {
      const row: Record<string, number> = { lag: data[0]?.lags[i] ?? i };
      for (const dim of data) {
        if (i < dim.values.length) {
          row[`d${dim.dimension_index}`] = dim.values[i]!;
        }
      }
      rows.push(row);
    }
    return rows;
  }, [data]);

  // Find chunk threshold: first lag where average autocorrelation drops below 0.5
  const chunkLag = useMemo(() => {
    if (data.length === 0) return null;
    const maxLen = Math.max(...data.map((d) => d.values.length));
    for (let i = 0; i < maxLen; i++) {
      let sum = 0;
      let count = 0;
      for (const dim of data) {
        if (i < dim.values.length) {
          sum += dim.values[i]!;
          count++;
        }
      }
      if (count > 0 && sum / count < 0.5) {
        return data[0]?.lags[i] ?? i;
      }
    }
    return null;
  }, [data]);

  // Limit dimensions shown to avoid visual clutter
  const shownDims = data.slice(0, 12);

  return (
    <Card className="p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-muted-foreground truncate">
          {title}
        </h4>
        {chunkLag != null && (
          <Badge variant="inline" className="shrink-0 text-[9px]">
            chunk at lag {chunkLag}
          </Badge>
        )}
      </div>

      <ResponsiveContainer width="100%" height={height}>
        <LineChart
          data={chartData}
          margin={{ top: 4, right: 8, bottom: 16, left: 0 }}
        >
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
          <XAxis
            dataKey="lag"
            tick={RECHARTS_AXIS_TICK}
            label={{ value: "Lag", position: "bottom", fontSize: 10, offset: 0, fill: "var(--muted-foreground)" }}
          />
          <YAxis
            tick={RECHARTS_AXIS_TICK}
            width={35}
            domain={[-0.2, 1]}
          />
          <RechartsTooltip
            contentStyle={RECHARTS_TOOLTIP_STYLE}
            wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
            cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }}
          />
          <ReferenceLine
            y={0.5}
            stroke="#f97316"
            strokeDasharray="4 2"
            label={{
              value: "0.5",
              position: "right",
              fontSize: 9,
              fill: "#f97316",
            }}
          />
          {shownDims.map((dim) => (
            <Line
              key={dim.dimension_index}
              dataKey={`d${dim.dimension_index}`}
              name={`dim ${dim.dimension_index}`}
              stroke={CHART_PALETTE[dim.dimension_index % CHART_PALETTE.length]}
              strokeWidth={1}
              dot={false}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </Card>
  );
}
