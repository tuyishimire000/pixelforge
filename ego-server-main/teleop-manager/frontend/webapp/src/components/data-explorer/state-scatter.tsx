// PCA scatter plot for start/end state visualization.

import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
} from "recharts";
import { Card } from "@/components/ui/card";
import { RECHARTS_TOOLTIP_STYLE, RECHARTS_TOOLTIP_WRAPPER, RECHARTS_AXIS_TICK, RECHARTS_GRID_STYLE } from "@/lib/chart-utils";

interface StateScatterProps {
  points: Array<{ episode_index: number; x: number; y: number }>;
  explainedVariance: number[];
}

export function StateScatter({ points, explainedVariance }: StateScatterProps) {
  if (!points || points.length === 0) return null;

  const pc1Label =
    explainedVariance.length > 0
      ? `PC1 (${(explainedVariance[0]! * 100).toFixed(1)}%)`
      : "PC1";
  const pc2Label =
    explainedVariance.length > 1
      ? `PC2 (${(explainedVariance[1]! * 100).toFixed(1)}%)`
      : "PC2";

  return (
    <Card className="p-3 space-y-2">
      <ResponsiveContainer width="100%" height={220}>
        <ScatterChart margin={{ top: 8, right: 12, bottom: 20, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
          <XAxis
            dataKey="x"
            type="number"
            tick={RECHARTS_AXIS_TICK}
            name={pc1Label}
            label={{ value: pc1Label, position: "bottom", fontSize: 10, offset: 0, fill: "var(--muted-foreground)" }}
          />
          <YAxis
            dataKey="y"
            type="number"
            tick={RECHARTS_AXIS_TICK}
            width={45}
            name={pc2Label}
            label={{
              value: pc2Label,
              angle: -90,
              position: "insideLeft",
              fontSize: 10,
              offset: 10,
              fill: "var(--muted-foreground)",
            }}
          />
          <RechartsTooltip
            contentStyle={RECHARTS_TOOLTIP_STYLE}
            wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
            cursor={{ strokeDasharray: "3 3", stroke: "var(--muted-foreground)" }}
            formatter={(value) => Number(value).toFixed(3)}
            labelFormatter={(_, payload) => {
              if (payload?.[0]?.payload) {
                return `Episode ${payload[0].payload.episode_index}`;
              }
              return "";
            }}
          />
          <Scatter
            data={points}
            fill="#3b82f6"
            fillOpacity={0.6}
            isAnimationActive={false}
          />
        </ScatterChart>
      </ResponsiveContainer>
    </Card>
  );
}
