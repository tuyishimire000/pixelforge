import { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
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
import { useProductivityAnalytics } from "@/lib/api/schedules";
import type { HourlyBucket } from "@/lib/types";
import type { Metric } from "@/components/schedules/productivity-tab";

interface Props {
  hourly: HourlyBucket[];
  metric: Metric;
  isLoading: boolean;
  availableDates: string[];
  category: string;
}

function formatHour(hour: number): string {
  if (hour === 0) return "12 AM";
  if (hour === 12) return "12 PM";
  return hour < 12 ? `${hour} AM` : `${hour - 12} PM`;
}

function formatDateLabel(dateStr: string): string {
  const d = new Date(dateStr + "T00:00:00");
  return d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

export function HourlyThroughputChart({ hourly, metric, isLoading, availableDates, category }: Props) {
  // null = "All days" (aggregated), number = index into availableDates
  const [dayIndex, setDayIndex] = useState<number | null>(null);

  const selectedDate = dayIndex !== null ? availableDates[dayIndex] : null;

  // Fetch single-day data when a specific day is selected
  const singleDayEnabled = selectedDate !== null;
  const singleDay = useProductivityAnalytics(
    selectedDate ?? "",
    selectedDate ?? "",
    category,
    singleDayEnabled,
  );
  const dayHourly = singleDayEnabled ? (singleDay.data?.hourly ?? []) : hourly;
  const dayLoading = singleDayEnabled ? singleDay.isLoading : isLoading;

  const canPrev = dayIndex === null ? availableDates.length > 0 : dayIndex > 0;
  const canNext = dayIndex !== null && dayIndex < availableDates.length - 1;

  function prev() {
    if (dayIndex === null) {
      setDayIndex(availableDates.length - 1);
    } else if (dayIndex > 0) {
      setDayIndex(dayIndex - 1);
    }
  }

  function next() {
    if (dayIndex !== null && dayIndex < availableDates.length - 1) {
      setDayIndex(dayIndex + 1);
    }
  }

  function reset() {
    setDayIndex(null);
  }

  if (isLoading) return <Skeleton className="h-[280px]" />;

  const isHours = metric === "hours";
  const hourMap = new Map(dayHourly.map((b) => [b.hour, b]));
  const allHours = Array.from({ length: 24 }, (_, i) => {
    const b = hourMap.get(i);
    return {
      hour: i,
      label: formatHour(i),
      value: isHours
        ? Math.round(((b?.total_duration_secs ?? 0) / 3600) * 100) / 100
        : (b?.episode_count ?? 0),
    };
  });

  const chartData = allHours.filter((d) => d.value > 0);
  const hasData = chartData.length > 0;

  return (
    <div className="rounded-lg border border-border/60 p-6">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-[13px] font-medium">
          {isHours ? "Recording Hours by Hour of Day" : "Episodes by Hour of Day"}
        </h3>
        <div className="flex items-center gap-1">
          <button
            onClick={prev}
            disabled={!canPrev}
            className="p-1 rounded hover:bg-muted disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
          >
            <ChevronLeft className="size-3.5" />
          </button>
          <button
            onClick={reset}
            className="text-[11px] font-medium px-2 py-0.5 rounded hover:bg-muted transition-colors min-w-[100px] text-center"
          >
            {selectedDate ? formatDateLabel(selectedDate) : "Past 24 hrs"}
          </button>
          <button
            onClick={next}
            disabled={!canNext}
            className="p-1 rounded hover:bg-muted disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
          >
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      </div>
      {dayLoading ? (
        <Skeleton className="h-[240px]" />
      ) : !hasData ? (
        <p className="text-[12px] text-muted-foreground text-center py-8">No data for this day</p>
      ) : (
        <ResponsiveContainer width="100%" height={240}>
          <BarChart data={chartData} margin={{ top: 4, right: 8, bottom: 4, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
            <XAxis
              dataKey="label"
              tick={RECHARTS_AXIS_TICK}
            />
            <YAxis tick={RECHARTS_AXIS_TICK} width={40} allowDecimals={isHours} domain={[0, "auto"]} />
            <Tooltip
              contentStyle={RECHARTS_TOOLTIP_STYLE}
              wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
              cursor={{ fill: "var(--muted)", opacity: 0.3 }}
              formatter={(value: number) => [
                isHours ? `${value.toFixed(2)}h` : `${value} episodes`,
                isHours ? "Hours" : "Count",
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
      )}
    </div>
  );
}
