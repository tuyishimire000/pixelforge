// Operator comparison: rolling average line chart and stats table.

import { useMemo, useState } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
  Legend,
} from "recharts";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { CHART_PALETTE, METRIC_CONFIG, type MetricKey, RECHARTS_TOOLTIP_STYLE, RECHARTS_TOOLTIP_WRAPPER, RECHARTS_AXIS_TICK, RECHARTS_GRID_STYLE } from "@/lib/chart-utils";
import type { EpisodeMetricsRow, OperatorAggregate } from "@/lib/api/dataset-analytics";

interface OperatorPerformanceProps {
  episodes: EpisodeMetricsRow[];
  operators: OperatorAggregate[];
  isLoading: boolean;
}

const SELECTABLE_METRICS: Array<{ value: MetricKey; label: string }> = [
  { value: "duration_secs", label: "Duration (s)" },
  { value: "mean_jerk", label: "Mean Jerk" },
  { value: "mean_action_norm", label: "Action Magnitude" },
  { value: "alignment_score", label: "Alignment" },
];

function getWeekKey(dateStr: string | null): string {
  if (!dateStr) return "unknown";
  const d = new Date(dateStr);
  const startOfWeek = new Date(d);
  startOfWeek.setDate(d.getDate() - d.getDay());
  return startOfWeek.toISOString().slice(0, 10);
}

export function OperatorPerformance({
  episodes,
  operators,
  isLoading,
}: OperatorPerformanceProps) {
  const [selectedMetric, setSelectedMetric] = useState<MetricKey>("duration_secs");

  const operatorNames = useMemo(
    () => operators.map((o) => o.operator_name),
    [operators],
  );

  const chartData = useMemo(() => {
    if (operatorNames.length < 2) return [];

    // Group episodes by week and operator
    const weekMap = new Map<string, Map<string, number[]>>();

    for (const ep of episodes) {
      const week = getWeekKey(ep.recorded_at);
      const opName = ep.operator_name ?? "Unknown";
      const val = ep[selectedMetric as keyof EpisodeMetricsRow];
      if (val == null || typeof val !== "number") continue;

      if (!weekMap.has(week)) weekMap.set(week, new Map());
      const opMap = weekMap.get(week)!;
      if (!opMap.has(opName)) opMap.set(opName, []);
      opMap.get(opName)!.push(val);
    }

    // Convert to chart data sorted by week
    const weeks = Array.from(weekMap.keys()).sort();
    return weeks.map((week) => {
      const opMap = weekMap.get(week)!;
      const datum: Record<string, number | string> = { week };
      for (const opName of operatorNames) {
        const values = opMap.get(opName);
        if (values && values.length > 0) {
          datum[opName] = values.reduce((a, b) => a + b, 0) / values.length;
        }
      }
      return datum;
    });
  }, [episodes, operatorNames, selectedMetric]);

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-[240px] w-full" />
        <Skeleton className="h-[120px] w-full" />
      </div>
    );
  }

  // Hide if fewer than 2 operators
  if (operators.length < 2) return null;

  const metricLabel =
    SELECTABLE_METRICS.find((m) => m.value === selectedMetric)?.label ?? selectedMetric;

  return (
    <div className="space-y-4">
      {/* Metric selector */}
      <div className="flex items-center gap-2">
        <span className="text-[10px] text-muted-foreground">Metric:</span>
        <Select
          value={selectedMetric}
          onValueChange={(v) => setSelectedMetric(v as MetricKey)}
        >
          <SelectTrigger className="h-7 w-[160px] text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {SELECTABLE_METRICS.map((m) => (
              <SelectItem key={m.value} value={m.value}>
                {m.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Rolling average line chart */}
      {chartData.length > 0 && (
        <Card className="p-3">
          <h4 className="text-xs font-medium text-muted-foreground mb-2">
            {metricLabel} by Operator (Weekly Average)
          </h4>
          <ResponsiveContainer width="100%" height={240}>
            <LineChart
              data={chartData}
              margin={{ top: 4, right: 8, bottom: 4, left: 0 }}
            >
              <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
              <XAxis dataKey="week" tick={RECHARTS_AXIS_TICK} />
              <YAxis tick={RECHARTS_AXIS_TICK} width={45} />
              <RechartsTooltip
                contentStyle={RECHARTS_TOOLTIP_STYLE}
                wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
                cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }}
              />
              <Legend
                wrapperStyle={{ fontSize: 10, color: "var(--muted-foreground)" }}
                iconSize={8}
              />
              {operatorNames.map((name, i) => (
                <Line
                  key={name}
                  dataKey={name}
                  name={name}
                  stroke={CHART_PALETTE[i % CHART_PALETTE.length]}
                  strokeWidth={1.5}
                  dot={{ r: 2 }}
                  connectNulls
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </Card>
      )}

      {/* Operator comparison table */}
      <div className="rounded-md border overflow-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="text-[10px]">Operator</TableHead>
              <TableHead className="text-[10px] w-16">Episodes</TableHead>
              <TableHead className="text-[10px] w-16">Avg Dur</TableHead>
              <TableHead className="text-[10px] w-14">Jerk</TableHead>
              <TableHead className="text-[10px] w-14">Align</TableHead>
              <TableHead className="text-[10px] w-20">Approved</TableHead>
              <TableHead className="text-[10px] w-20">Rejected</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {operators.map((op, i) => (
              <TableRow key={op.operator_name}>
                <TableCell className="text-[10px]">
                  <div className="flex items-center gap-1.5">
                    <span
                      className="inline-block size-2 rounded-full shrink-0"
                      style={{
                        backgroundColor: CHART_PALETTE[i % CHART_PALETTE.length],
                      }}
                    />
                    {op.operator_name}
                  </div>
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {op.episode_count}
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {op.mean_duration.toFixed(1)}s
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {op.mean_jerk != null ? op.mean_jerk.toFixed(2) : "--"}
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {op.mean_alignment != null
                    ? `${(op.mean_alignment * 100).toFixed(0)}%`
                    : "--"}
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono text-success">
                  {op.approved_count}
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono text-destructive">
                  {op.rejected_count}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
