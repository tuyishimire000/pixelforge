import { useState, useMemo } from "react";
import { Monitor, Eye, TrendingUp, TrendingDown, Clock, CheckCircle, Film, Hash, AlertCircle, RefreshCw } from "lucide-react";
import { cn } from "@/lib/utils";
import { useProductivityAnalytics } from "@/lib/api/schedules";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";
import { WeeklyThroughputChart } from "@/components/schedules/weekly-throughput-chart";
import { HourlyThroughputChart } from "@/components/schedules/hourly-throughput-chart";
import { DailyTrendChart } from "@/components/schedules/daily-trend-chart";
import { OperatorThroughputTable } from "@/components/schedules/operator-throughput-table";
import type { ShiftCategory } from "@/lib/types";

export type Metric = "episodes" | "hours";

type Preset = "7d" | "14d" | "30d";

const PRESETS: { value: Preset; label: string }[] = [
  { value: "7d", label: "7 Days" },
  { value: "14d", label: "14 Days" },
  { value: "30d", label: "30 Days" },
];

function toISODate(d: Date): string {
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function getDateRange(preset: Preset): { start: string; end: string } {
  const end = new Date();
  const start = new Date();
  const days = preset === "7d" ? 7 : preset === "14d" ? 14 : 30;
  start.setDate(end.getDate() - days + 1);
  return { start: toISODate(start), end: toISODate(end) };
}

function formatDelta(current: number, prior: number): { pct: string; positive: boolean } | null {
  if (prior === 0 && current === 0) return null;
  if (prior === 0) return { pct: "+100%", positive: true };
  const pct = ((current - prior) / prior) * 100;
  const sign = pct >= 0 ? "+" : "";
  return { pct: `${sign}${pct.toFixed(0)}%`, positive: pct >= 0 };
}

export function ProductivityTab() {
  const [preset, setPreset] = useState<Preset>("7d");
  const [category, setCategory] = useState<ShiftCategory>("teleop");
  const [metric, setMetric] = useState<Metric>("episodes");

  const { start, end } = useMemo(() => getDateRange(preset), [preset]);
  const { data, isLoading, isError, refetch } = useProductivityAnalytics(start, end, category);

  // Compute KPI values
  const totalEpisodes = data?.operators.reduce((s, o) => s + o.episode_count, 0) ?? 0;
  const totalDurationSecs = data?.operators.reduce((s, o) => s + o.total_duration_secs, 0) ?? 0;
  const totalHours = totalDurationSecs / 3600;

  const weightedAvgDuration = useMemo(() => {
    if (!data?.operators.length) return 0;
    const totalEps = data.operators.reduce((s, o) => s + o.episode_count, 0);
    if (totalEps === 0) return 0;
    const totalDur = data.operators.reduce((s, o) => s + o.total_duration_secs, 0);
    return totalDur / totalEps;
  }, [data]);

  const overallPassRate = useMemo(() => {
    if (!data?.operators.length) return null;
    const approved = data.operators.reduce((s, o) => s + o.qc_approved, 0);
    const rejected = data.operators.reduce((s, o) => s + o.qc_rejected, 0);
    const total = approved + rejected;
    return total > 0 ? approved / total : null;
  }, [data]);

  const episodeDelta = data ? formatDelta(totalEpisodes, data.prior_episode_count) : null;
  const hoursDelta = data ? formatDelta(totalDurationSecs, data.prior_total_duration_secs) : null;

  return (
    <div className="space-y-6">
      {/* Controls row */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          {/* Preset toggle */}
          <SegmentedControl value={preset} onValueChange={(v) => setPreset(v as Preset)}>
            {PRESETS.map((p) => (
              <SegmentedControlItem key={p.value} value={p.value}>
                {p.label}
              </SegmentedControlItem>
            ))}
          </SegmentedControl>

          {/* Metric toggle */}
          <SegmentedControl value={metric} onValueChange={(v) => setMetric(v as Metric)}>
            <SegmentedControlItem value="episodes">
              <Hash className="size-3" />
              Episodes
            </SegmentedControlItem>
            <SegmentedControlItem value="hours">
              <Clock className="size-3" />
              Hours
            </SegmentedControlItem>
          </SegmentedControl>
        </div>

        {/* Category toggle */}
        <SegmentedControl value={category} onValueChange={(v) => setCategory(v as ShiftCategory)}>
          <SegmentedControlItem value="teleop">
            <Monitor className="size-3.5" />
            Teleop
          </SegmentedControlItem>
          <SegmentedControlItem value="ego">
            <Eye className="size-3.5" />
            Ego
          </SegmentedControlItem>
        </SegmentedControl>
      </div>

      {/* Error state */}
      {isError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 flex items-center justify-between">
          <div className="flex items-center gap-2 text-destructive text-sm">
            <AlertCircle className="size-4" />
            Failed to load productivity data
          </div>
          <button
            onClick={() => refetch()}
            className="flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
          >
            <RefreshCw className="size-3.5" />
            Retry
          </button>
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-4 gap-4">
        <KpiCard
          icon={Film}
          label="Total Episodes"
          value={totalEpisodes.toLocaleString()}
          delta={episodeDelta}
          isLoading={isLoading}
        />
        <KpiCard
          icon={Clock}
          label="Recording Hours"
          value={`${totalHours.toFixed(1)}h`}
          delta={hoursDelta}
          isLoading={isLoading}
        />
        <KpiCard
          icon={Clock}
          label="Avg Duration"
          value={weightedAvgDuration > 0 ? formatSeconds(weightedAvgDuration) : "—"}
          isLoading={isLoading}
        />
        <KpiCard
          icon={CheckCircle}
          label="QC Pass Rate"
          value={overallPassRate !== null ? `${(overallPassRate * 100).toFixed(0)}%` : "—"}
          valueColor={
            overallPassRate !== null
              ? overallPassRate >= 0.8
                ? "text-emerald-500"
                : overallPassRate >= 0.6
                  ? "text-amber-500"
                  : "text-red-500"
              : undefined
          }
          isLoading={isLoading}
        />
      </div>

      {/* Weekly Throughput */}
      {!isLoading && (data?.daily?.length ?? 0) > 0 && (
        <WeeklyThroughputChart daily={data?.daily ?? []} metric={metric} isLoading={false} />
      )}

      {/* Charts row */}
      {!isLoading && (
        <div className="grid grid-cols-2 gap-4">
          {(data?.hourly?.length ?? 0) > 0 && (
            <HourlyThroughputChart
              hourly={data?.hourly ?? []}
              metric={metric}
              isLoading={false}
              availableDates={(data?.daily ?? []).map((d) => d.date).sort()}
              category={category}
            />
          )}
          {(data?.daily?.length ?? 0) > 0 && (
            <DailyTrendChart
              daily={data?.daily ?? []}
              operatorDaily={data?.operator_daily ?? []}
              metric={metric}
              isLoading={false}
            />
          )}
        </div>
      )}

      {/* Operator table */}
      <OperatorThroughputTable operators={data?.operators ?? []} metric={metric} isLoading={isLoading} />
    </div>
  );
}

// ---- Helper components ----

function formatSeconds(secs: number): string {
  if (secs < 60) return `${secs.toFixed(1)}s`;
  const mins = Math.floor(secs / 60);
  const remainder = Math.round(secs % 60);
  return `${mins}m ${remainder}s`;
}

function KpiCard({
  icon: Icon,
  label,
  value,
  delta,
  valueColor,
  isLoading,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: string;
  delta?: { pct: string; positive: boolean } | null;
  valueColor?: string;
  isLoading: boolean;
}) {
  return (
    <div className="rounded-lg border border-border/60 p-4">
      <div className="flex items-center gap-2 text-muted-foreground mb-2">
        <Icon className="size-3.5" />
        <span className="text-[11px] font-medium uppercase tracking-wider">{label}</span>
      </div>
      {isLoading ? (
        <div className="h-8 w-20 rounded bg-muted animate-pulse" />
      ) : (
        <div className="flex items-baseline gap-2">
          <span className={cn("text-2xl font-semibold tabular-nums", valueColor)}>{value}</span>
          {delta && (
            <span
              className={cn(
                "inline-flex items-center gap-0.5 text-[11px] font-medium",
                delta.positive ? "text-emerald-500" : "text-red-500",
              )}
            >
              {delta.positive ? (
                <TrendingUp className="size-3" />
              ) : (
                <TrendingDown className="size-3" />
              )}
              {delta.pct}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
