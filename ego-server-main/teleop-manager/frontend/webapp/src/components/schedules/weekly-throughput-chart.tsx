import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import {
  CHART_PALETTE,
  RECHARTS_TOOLTIP_STYLE,
  RECHARTS_TOOLTIP_WRAPPER,
  RECHARTS_AXIS_TICK,
  RECHARTS_GRID_STYLE,
} from "@/lib/chart-utils";
import { Skeleton } from "@/components/ui/skeleton";
import type { DailyBucket } from "@/lib/types";
import type { Metric } from "@/components/schedules/productivity-tab";

interface Props {
  daily: DailyBucket[];
  metric: Metric;
  isLoading: boolean;
}

function formatLabel(dateStr: string): string {
  const d = new Date(dateStr + "T00:00:00");
  return d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

export function WeeklyThroughputChart({ daily, metric, isLoading }: Props) {
  const isHours = metric === "hours";
  if (isLoading) return <Skeleton className="h-[280px]" />;

  // Simple chronological bars — one bar per day, sorted by date
  const sorted = [...daily].sort((a, b) => a.date.localeCompare(b.date));

  if (sorted.length === 0) {
    return (
      <div className="rounded-lg border border-border/60 p-6">
        <h3 className="text-[13px] font-medium mb-4">
          {isHours ? "Daily Recording Hours" : "Daily Episode Count"}
        </h3>
        <p className="text-[12px] text-muted-foreground text-center py-8">No data in this range</p>
      </div>
    );
  }

  const chartData = sorted.map((bucket) => ({
    label: formatLabel(bucket.date),
    date: bucket.date,
    value: isHours
      ? Math.round((bucket.total_duration_secs / 3600) * 100) / 100
      : bucket.episode_count,
  }));

  return (
    <div className="rounded-lg border border-border/60 p-6">
      <h3 className="text-[13px] font-medium mb-4">
        {isHours ? "Daily Recording Hours" : "Daily Episode Count"}
      </h3>
      <ResponsiveContainer width="100%" height={240}>
        <BarChart data={chartData} margin={{ top: 4, right: 8, bottom: 4, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
          <XAxis dataKey="label" tick={RECHARTS_AXIS_TICK} />
          <YAxis tick={RECHARTS_AXIS_TICK} width={40} allowDecimals={isHours} domain={[0, "auto"]} />
          <Tooltip
            contentStyle={RECHARTS_TOOLTIP_STYLE}
            wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
            cursor={{ fill: "var(--muted)", opacity: 0.3 }}
            formatter={(value: number) => [
              isHours ? `${value.toFixed(2)}h` : `${value} episodes`,
              isHours ? "Hours" : "Episodes",
            ]}
          />
          <Bar
            dataKey="value"
            fill={CHART_PALETTE[0]}
            radius={[3, 3, 0, 0]}
            isAnimationActive={false}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
