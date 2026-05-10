import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from "recharts";
import {
  CHART_PALETTE,
  RECHARTS_TOOLTIP_STYLE,
  RECHARTS_TOOLTIP_WRAPPER,
  RECHARTS_AXIS_TICK,
  RECHARTS_GRID_STYLE,
} from "@/lib/chart-utils";
import { Skeleton } from "@/components/ui/skeleton";
import type { DailyBucket, OperatorDailyBucket } from "@/lib/types";
import type { Metric } from "@/components/schedules/productivity-tab";

interface Props {
  daily: DailyBucket[];
  operatorDaily: OperatorDailyBucket[];
  metric: Metric;
  isLoading: boolean;
}

function formatDate(dateStr: string): string {
  const d = new Date(dateStr + "T00:00:00");
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function toHours(secs: number): number {
  return Math.round((secs / 3600) * 100) / 100;
}

export function DailyTrendChart({ daily, operatorDaily, metric, isLoading }: Props) {
  if (isLoading) return <Skeleton className="h-[280px]" />;

  const isHours = metric === "hours";

  if (daily.length === 0) {
    return (
      <div className="rounded-lg border border-border/60 p-6">
        <h3 className="text-[13px] font-medium mb-4">
          {isHours ? "Daily Recording Hours Trend" : "Daily Episode Trend"}
        </h3>
        <p className="text-[12px] text-muted-foreground text-center py-8">No data in this range</p>
      </div>
    );
  }

  // Collect unique operators, assign safe keys (op_0, op_1, ...)
  const operatorList: { id: string; name: string; key: string }[] = [];
  const seen = new Set<string>();
  for (const b of operatorDaily) {
    if (b.operator_id && !seen.has(b.operator_id)) {
      seen.add(b.operator_id);
      operatorList.push({
        id: b.operator_id,
        name: b.operator_name ?? b.operator_id.slice(0, 8),
        key: `op_${operatorList.length}`,
      });
    }
  }

  // Build per-operator-per-date maps
  const opDailyMap = new Map<string, Map<string, OperatorDailyBucket>>();
  for (const b of operatorDaily) {
    if (!opDailyMap.has(b.date)) opDailyMap.set(b.date, new Map());
    opDailyMap.get(b.date)!.set(b.operator_id, b);
  }

  const dates = Array.from(new Set(daily.map((d) => d.date))).sort();

  const chartData = dates.map((date) => {
    const row: Record<string, number | string> = {
      date,
      label: formatDate(date),
    };
    for (const op of operatorList) {
      const ob = opDailyMap.get(date)?.get(op.id);
      row[op.key] = isHours ? toHours(ob?.total_duration_secs ?? 0) : (ob?.episode_count ?? 0);
    }
    return row;
  });

  return (
    <div className="rounded-lg border border-border/60 p-6">
      <h3 className="text-[13px] font-medium mb-4">
        {isHours ? "Daily Recording Hours Trend" : "Daily Episode Trend"}
      </h3>
      <ResponsiveContainer width="100%" height={240}>
        <LineChart data={chartData} margin={{ top: 4, right: 8, bottom: 4, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
          <XAxis dataKey="label" tick={RECHARTS_AXIS_TICK} />
          <YAxis tick={RECHARTS_AXIS_TICK} width={40} allowDecimals={isHours} domain={[0, "auto"]} />
          <Tooltip
            contentStyle={RECHARTS_TOOLTIP_STYLE}
            wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
            cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }}
            formatter={(value: number) => [
              isHours ? `${value.toFixed(2)}h` : `${value} episodes`,
            ]}
          />
          <Legend wrapperStyle={{ fontSize: 10, color: "var(--muted-foreground)" }} />
          {operatorList.map((op, i) => (
            <Line
              key={op.key}
              type="monotone"
              dataKey={op.key}
              name={op.name}
              stroke={CHART_PALETTE[i % CHART_PALETTE.length]}
              strokeWidth={1.5}
              dot={{ r: 2 }}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
