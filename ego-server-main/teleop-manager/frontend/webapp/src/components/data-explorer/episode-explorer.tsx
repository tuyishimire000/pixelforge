// Scatter plot and sortable table for per-episode metric exploration.

import { useState, useMemo } from "react";
import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
  Cell,
} from "recharts";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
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
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import {
  CHART_PALETTE,
  QC_STATUS_COLORS,
  METRIC_CONFIG,
  type MetricKey,
  RECHARTS_TOOLTIP_STYLE,
  RECHARTS_TOOLTIP_WRAPPER,
  RECHARTS_AXIS_TICK,
  RECHARTS_GRID_STYLE,
} from "@/lib/chart-utils";
import type { EpisodeMetricsRow } from "@/lib/api/dataset-analytics";

interface EpisodeExplorerProps {
  episodes: EpisodeMetricsRow[];
  isLoading: boolean;
}

type AxisKey = MetricKey | "dataset_index" | "episode_index";

const AXIS_OPTIONS: Array<{ value: AxisKey; label: string }> = [
  { value: "dataset_index", label: "Dataset Index" },
  { value: "episode_index", label: "Episode Index" },
  { value: "duration_secs", label: "Duration (s)" },
  { value: "mean_jerk", label: "Mean Jerk" },
  { value: "mean_action_norm", label: "Action Magnitude" },
  { value: "alignment_score", label: "Alignment" },
];

type ColorByKey = "qc_status" | "operator" | "collection";
const COLOR_BY_OPTIONS: Array<{ value: ColorByKey; label: string }> = [
  { value: "qc_status", label: "QC Status" },
  { value: "operator", label: "Operator" },
  { value: "collection", label: "Collection" },
];

function getColorForPoint(
  ep: EpisodeMetricsRow,
  colorBy: ColorByKey,
  categoryMap: Map<string, number>,
): string {
  if (colorBy === "qc_status") {
    return QC_STATUS_COLORS[ep.qc_status ?? "pending"] ?? "#8e8e93";
  }
  const key = colorBy === "operator"
    ? (ep.operator_name ?? "Unknown")
    : (ep.collection_name ?? "Unknown");
  const idx = categoryMap.get(key) ?? 0;
  return CHART_PALETTE[idx % CHART_PALETTE.length] ?? "#8e8e93";
}

type SortDir = "asc" | "desc" | null;
interface SortState {
  column: string;
  direction: SortDir;
}

const TABLE_COLUMNS = [
  { key: "dataset_index", label: "Idx", width: "w-12" },
  { key: "duration_secs", label: "Duration", width: "w-16" },
  { key: "qc_status", label: "QC", width: "w-16" },
  { key: "mean_jerk", label: "Jerk", width: "w-14" },
  { key: "alignment_score", label: "Align", width: "w-14" },
  { key: "operator_name", label: "Operator", width: "w-24" },
] as const;

export function EpisodeExplorer({ episodes, isLoading }: EpisodeExplorerProps) {
  const [xAxis, setXAxis] = useState<AxisKey>("dataset_index");
  const [yAxis, setYAxis] = useState<AxisKey>("duration_secs");
  const [colorBy, setColorBy] = useState<ColorByKey>("qc_status");
  const [sort, setSort] = useState<SortState>({ column: "dataset_index", direction: "asc" });

  const categoryMap = useMemo(() => {
    const map = new Map<string, number>();
    let idx = 0;
    for (const ep of episodes) {
      const key = colorBy === "operator"
        ? (ep.operator_name ?? "Unknown")
        : colorBy === "collection"
          ? (ep.collection_name ?? "Unknown")
          : (ep.qc_status ?? "pending");
      if (!map.has(key)) {
        map.set(key, idx++);
      }
    }
    return map;
  }, [episodes, colorBy]);

  const scatterData = useMemo(() => {
    return episodes
      .map((ep) => ({
        x: Number(ep[xAxis as keyof EpisodeMetricsRow] ?? 0),
        y: Number(ep[yAxis as keyof EpisodeMetricsRow] ?? 0),
        ep,
      }))
      .filter((d) => !isNaN(d.x) && !isNaN(d.y));
  }, [episodes, xAxis, yAxis]);

  const sortedEpisodes = useMemo(() => {
    if (!sort.direction) return episodes;
    const sorted = [...episodes].sort((a, b) => {
      const aVal = a[sort.column as keyof EpisodeMetricsRow];
      const bVal = b[sort.column as keyof EpisodeMetricsRow];
      if (aVal == null && bVal == null) return 0;
      if (aVal == null) return 1;
      if (bVal == null) return -1;
      if (typeof aVal === "number" && typeof bVal === "number") {
        return sort.direction === "asc" ? aVal - bVal : bVal - aVal;
      }
      const sA = String(aVal);
      const sB = String(bVal);
      return sort.direction === "asc" ? sA.localeCompare(sB) : sB.localeCompare(sA);
    });
    return sorted;
  }, [episodes, sort]);

  function toggleSort(column: string) {
    setSort((prev) => {
      if (prev.column !== column) return { column, direction: "asc" };
      if (prev.direction === "asc") return { column, direction: "desc" };
      if (prev.direction === "desc") return { column, direction: null };
      return { column, direction: "asc" };
    });
  }

  function getSortIcon(column: string) {
    if (sort.column !== column || !sort.direction) {
      return <ArrowUpDown className="size-3 text-muted-foreground/50" />;
    }
    return sort.direction === "asc"
      ? <ArrowUp className="size-3" />
      : <ArrowDown className="size-3" />;
  }

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-[280px] w-full" />
        <Skeleton className="h-[200px] w-full" />
      </div>
    );
  }

  if (episodes.length === 0) {
    return (
      <p className="text-sm text-muted-foreground py-6 text-center">
        No episode metrics available.
      </p>
    );
  }

  const xLabel = AXIS_OPTIONS.find((o) => o.value === xAxis)?.label ?? xAxis;
  const yLabel = AXIS_OPTIONS.find((o) => o.value === yAxis)?.label ?? yAxis;

  return (
    <div className="space-y-4">
      {/* Controls */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-1.5">
          <span className="text-[10px] text-muted-foreground">X:</span>
          <Select value={xAxis} onValueChange={(v) => setXAxis(v as AxisKey)}>
            <SelectTrigger className="h-7 w-[140px] text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {AXIS_OPTIONS.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="text-[10px] text-muted-foreground">Y:</span>
          <Select value={yAxis} onValueChange={(v) => setYAxis(v as AxisKey)}>
            <SelectTrigger className="h-7 w-[140px] text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {AXIS_OPTIONS.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="text-[10px] text-muted-foreground">Color:</span>
          <Select value={colorBy} onValueChange={(v) => setColorBy(v as ColorByKey)}>
            <SelectTrigger className="h-7 w-[120px] text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {COLOR_BY_OPTIONS.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {/* Scatter chart */}
      <Card className="p-3">
        <ResponsiveContainer width="100%" height={280}>
          <ScatterChart margin={{ top: 8, right: 12, bottom: 20, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
            <XAxis
              dataKey="x"
              type="number"
              name={xLabel}
              tick={RECHARTS_AXIS_TICK}
              label={{ value: xLabel, position: "bottom", fontSize: 10, offset: 0, fill: "var(--muted-foreground)" }}
            />
            <YAxis
              dataKey="y"
              type="number"
              name={yLabel}
              tick={RECHARTS_AXIS_TICK}
              width={45}
              label={{
                value: yLabel,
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
              labelFormatter={() => ""}
            />
            <Scatter data={scatterData} isAnimationActive={false}>
              {scatterData.map((d, i) => (
                <Cell
                  key={i}
                  fill={getColorForPoint(d.ep, colorBy, categoryMap)}
                  r={3}
                />
              ))}
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>

        {/* Legend */}
        <div className="flex flex-wrap gap-x-3 gap-y-1 mt-2 px-1">
          {Array.from(categoryMap.entries()).map(([name, idx]) => (
            <div key={name} className="flex items-center gap-1 text-[9px]">
              <span
                className="inline-block size-2 rounded-full shrink-0"
                style={{
                  backgroundColor:
                    colorBy === "qc_status"
                      ? (QC_STATUS_COLORS[name] ?? "#8e8e93")
                      : CHART_PALETTE[idx % CHART_PALETTE.length],
                }}
              />
              <span className="text-muted-foreground capitalize">
                {name.replace("_", " ")}
              </span>
            </div>
          ))}
        </div>
      </Card>

      {/* Episodes table */}
      <div className="rounded-md border overflow-auto max-h-[400px]">
        <Table>
          <TableHeader>
            <TableRow>
              {TABLE_COLUMNS.map((col) => (
                <TableHead
                  key={col.key}
                  className={cn("text-[10px] cursor-pointer select-none", col.width)}
                  onClick={() => toggleSort(col.key)}
                >
                  <div className="flex items-center gap-1">
                    {col.label}
                    {getSortIcon(col.key)}
                  </div>
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {sortedEpisodes.slice(0, 200).map((ep) => (
              <TableRow key={ep.episode_id}>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {ep.dataset_index}
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {ep.duration_secs.toFixed(1)}s
                </TableCell>
                <TableCell className="text-[10px]">
                  {ep.qc_status ? (
                    <Badge
                      variant="inline"
                      className="text-[9px]"
                      style={{
                        color: QC_STATUS_COLORS[ep.qc_status] ?? "#8e8e93",
                      }}
                    >
                      {ep.qc_status}
                    </Badge>
                  ) : (
                    <span className="text-muted-foreground">--</span>
                  )}
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {ep.mean_jerk != null ? ep.mean_jerk.toFixed(2) : "--"}
                </TableCell>
                <TableCell className="text-[10px] tabular-nums font-mono">
                  {ep.alignment_score != null
                    ? `${(ep.alignment_score * 100).toFixed(0)}%`
                    : "--"}
                </TableCell>
                <TableCell className="text-[10px] truncate max-w-[100px]">
                  {ep.operator_name ?? "--"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {episodes.length > 200 && (
        <p className="text-[10px] text-muted-foreground text-center">
          Showing first 200 of {episodes.length} episodes
        </p>
      )}
    </div>
  );
}
