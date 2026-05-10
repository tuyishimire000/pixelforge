/**
 * ParquetViewer — generic Parquet data visualizer for LeRobot datasets.
 *
 * Auto-discovers numeric columns from the Parquet schema, renders each as a
 * time-series line chart (scalar or multi-dimensional), with a paginated raw
 * data table view. Works with any LeRobot dataset — no robot-specific assumptions.
 *
 * Designed as a compact, sidebar-embeddable component.
 */

import { useState, useMemo, useCallback, useEffect } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ReferenceLine,
  ResponsiveContainer,
} from "recharts";
import { cn } from "@/lib/utils";
import {
  RECHARTS_TOOLTIP_STYLE,
  RECHARTS_AXIS_TICK,
  RECHARTS_GRID_STYLE,
  RECHARTS_TOOLTIP_WRAPPER,
} from "@/lib/chart-utils";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  useEpisodeParquetData,
  type ParquetDataResponse,
} from "@/lib/api/episodes";

// ─── Types ───────────────────────────────────────────────────────────────────

interface ParquetViewerProps {
  episodeId: string;
  /** Current video time in seconds — for cursor sync */
  currentVideoTime?: number;
  /** Callback when user clicks on chart — to seek video */
  onSeekToTime?: (seconds: number) => void;
  /** Optional second episode to overlay for comparison */
  comparisonEpisodeId?: string;
  className?: string;
}

// ─── Constants ───────────────────────────────────────────────────────────────

/** 12-color palette that cycles for any number of dimensions. */
const PALETTE = [
  "#3b82f6", // blue-500
  "#6366f1", // indigo-500
  "#8b5cf6", // violet-500
  "#06b6d4", // cyan-500
  "#10b981", // emerald-500
  "#14b8a6", // teal-500
  "#f97316", // orange-500
  "#ef4444", // red-500
  "#ec4899", // pink-500
  "#84cc16", // lime-500
  "#f59e0b", // amber-500
  "#64748b", // slate-500
] as const;

/** Structural columns excluded from auto-selection. */
const STRUCTURAL_COLUMNS = new Set([
  "timestamp",
  "frame_index",
  "episode_index",
  "index",
  "task_index",
  "next.done",
]);


// ─── Data transformation ─────────────────────────────────────────────────────

interface ChartDatum {
  time: number;
  frame: number;
  [key: string]: number;
}

function buildChartData(
  data: ParquetDataResponse,
  columnName: string,
): ChartDatum[] {
  const col = data.columns[columnName];
  if (!col || !Array.isArray(col.data) || col.data.length === 0) return [];

  const fps = data.fps || 30;
  const result: ChartDatum[] = [];

  for (let i = 0; i < col.data.length; i++) {
    const row = col.data[i];
    const datum: ChartDatum = {
      time: Number(((data.offset + i) / fps).toFixed(3)),
      frame: data.offset + i,
    };

    if (Array.isArray(row)) {
      for (let j = 0; j < row.length; j++) {
        datum[`d${j}`] = row[j] as number;
      }
    } else {
      datum.d0 = row as number;
    }

    result.push(datum);
  }

  return result;
}

// ─── Dimension labels ────────────────────────────────────────────────────────

/** Columns whose dimensions follow the arm-joint convention. */
const ARM_COLUMNS = new Set([
  "observation.state",
  "action",
]);

const JOINT_NAMES_7 = ["J1", "J2", "J3", "J4", "J5", "J6", "Grip"];

/**
 * Returns a human-readable label for dimension `dimIdx` of a column.
 *
 * For observation.state / action with known arm layouts:
 *   7-DOF  (single arm)  → J1…J6, Grip
 *   14-DOF (bimanual)    → L.J1…L.J6, L.Grip, R.J1…R.J6, R.Grip
 *
 * Everything else falls back to d0, d1, …
 */
function dimLabel(columnName: string, dimIdx: number, totalDims: number): string {
  if (!ARM_COLUMNS.has(columnName)) return `d${dimIdx}`;

  if (totalDims === 7) {
    return JOINT_NAMES_7[dimIdx] ?? `d${dimIdx}`;
  }

  if (totalDims === 14) {
    if (dimIdx < 7) {
      return `L.${JOINT_NAMES_7[dimIdx] ?? dimIdx}`;
    }
    return `R.${JOINT_NAMES_7[dimIdx - 7] ?? (dimIdx - 7)}`;
  }

  // Unknown layout — fall back
  return `d${dimIdx}`;
}

/** Returns arm group info for bimanual columns so the UI can render separators. */
function armGroups(
  columnName: string,
  totalDims: number,
): Array<{ label: string; start: number; end: number }> | null {
  if (!ARM_COLUMNS.has(columnName)) return null;
  if (totalDims === 14) {
    return [
      { label: "Left", start: 0, end: 7 },
      { label: "Right", start: 7, end: 14 },
    ];
  }
  if (totalDims === 7) {
    return [{ label: "Arm", start: 0, end: 7 }];
  }
  return null;
}

// ─── Column chart ────────────────────────────────────────────────────────────

interface ColumnChartProps {
  title: string;
  data: ChartDatum[];
  comparisonData?: ChartDatum[];
  dimensions: number;
  visibleDims: Set<number>;
  onToggleDim: (dim: number) => void;
  currentVideoTime?: number;
  onSeekToTime?: (seconds: number) => void;
  height?: number;
}

function ColumnChart({
  title,
  data,
  comparisonData,
  dimensions,
  visibleDims,
  onToggleDim,
  currentVideoTime,
  onSeekToTime,
  height = 180,
}: ColumnChartProps) {
  const handleClick = useCallback(
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (e: any) => {
      if (e?.activeLabel != null && onSeekToTime) {
        onSeekToTime(parseFloat(String(e.activeLabel)));
      }
    },
    [onSeekToTime],
  );

  if (data.length === 0) return null;

  return (
    <Card className="p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-muted-foreground truncate">
          {title}
        </h4>
        <Badge variant="inline" className="shrink-0">
          {ARM_COLUMNS.has(title) && dimensions === 14
            ? "bimanual"
            : ARM_COLUMNS.has(title) && dimensions === 7
              ? "single arm"
              : `${dimensions}d`}
        </Badge>
      </div>

      <ResponsiveContainer width="100%" height={height}>
        <LineChart
          data={data}
          onClick={handleClick}
          margin={{ top: 4, right: 8, bottom: 4, left: 0 }}
        >
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...RECHARTS_GRID_STYLE} />
          <XAxis
            dataKey="time"
            type="number"
            domain={["dataMin", "dataMax"]}
            tick={RECHARTS_AXIS_TICK}
            tickFormatter={(v: number) => `${v.toFixed(1)}s`}
          />
          <YAxis tick={RECHARTS_AXIS_TICK} width={40} />
          <RechartsTooltip
            contentStyle={RECHARTS_TOOLTIP_STYLE}
            wrapperStyle={RECHARTS_TOOLTIP_WRAPPER}
            labelFormatter={(v) => `${Number(v).toFixed(3)}s`}
            cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }}
          />

          {currentVideoTime !== undefined && (
            <ReferenceLine
              x={currentVideoTime}
              stroke="#ef4444"
              strokeWidth={1.5}
              strokeDasharray="4 2"
            />
          )}

          {Array.from({ length: dimensions }, (_, i) =>
            visibleDims.has(i) ? (
              <Line
                key={`d${i}`}
                dataKey={`d${i}`}
                name={dimLabel(title, i, dimensions)}
                stroke={PALETTE[i % PALETTE.length]}
                strokeWidth={1.5}
                dot={false}
                animationDuration={0}
                isAnimationActive={false}
              />
            ) : null,
          )}

          {comparisonData &&
            comparisonData.length > 0 &&
            Array.from({ length: dimensions }, (_, i) =>
              visibleDims.has(i) ? (
                <Line
                  key={`cmp-d${i}`}
                  data={comparisonData}
                  dataKey={`d${i}`}
                  name={`${dimLabel(title, i, dimensions)} (cmp)`}
                  stroke={PALETTE[i % PALETTE.length]}
                  strokeWidth={1}
                  strokeDasharray="4 3"
                  dot={false}
                  animationDuration={0}
                  isAnimationActive={false}
                />
              ) : null,
            )}
        </LineChart>
      </ResponsiveContainer>

      {/* Dimension toggles */}
      {dimensions > 1 && (() => {
        const groups = armGroups(title, dimensions);
        if (groups && groups.length > 1) {
          return (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              {groups.map((group) => (
                <div key={group.label} className="flex items-center gap-1">
                  <span className="text-[8px] font-medium text-muted-foreground uppercase tracking-wider mr-0.5">
                    {group.label}
                  </span>
                  {Array.from({ length: group.end - group.start }, (_, j) => {
                    const i = group.start + j;
                    const color = PALETTE[i % PALETTE.length];
                    const active = visibleDims.has(i);
                    return (
                      <button
                        key={i}
                        type="button"
                        onClick={() => onToggleDim(i)}
                        className={cn(
                          "inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[9px] font-mono font-medium transition-colors",
                          active
                            ? ""
                            : "opacity-35 hover:opacity-60",
                        )}
                        style={{
                          backgroundColor: active ? `${color}20` : undefined,
                          color: active ? color : "var(--muted-foreground)",
                        }}
                      >
                        <span
                          className="size-1.5 rounded-full shrink-0"
                          style={{ backgroundColor: color }}
                        />
                        {dimLabel(title, i, dimensions)}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          );
        }
        return (
          <div className="flex flex-wrap gap-1">
            {Array.from({ length: dimensions }, (_, i) => {
              const color = PALETTE[i % PALETTE.length];
              const active = visibleDims.has(i);
              return (
                <button
                  key={i}
                  type="button"
                  onClick={() => onToggleDim(i)}
                  className={cn(
                    "inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[9px] font-mono font-medium transition-colors",
                    active
                      ? ""
                      : "opacity-35 hover:opacity-60",
                  )}
                  style={{
                    backgroundColor: active ? `${color}20` : undefined,
                    color: active ? color : "var(--muted-foreground)",
                  }}
                >
                  <span
                    className="size-1.5 rounded-full shrink-0"
                    style={{ backgroundColor: color }}
                  />
                  {dimLabel(title, i, dimensions)}
                </button>
              );
            })}
          </div>
        );
      })()}
    </Card>
  );
}

// ─── Main component ──────────────────────────────────────────────────────────

export function ParquetViewer({
  episodeId,
  currentVideoTime,
  onSeekToTime,
  comparisonEpisodeId,
  className,
}: ParquetViewerProps) {
  const downsample = 2;
  const [selectedColumns, setSelectedColumns] = useState<Set<string> | null>(
    null,
  );
  // Per-column visible dimensions: column name → Set<dim index>
  const [visibleDims, setVisibleDims] = useState<
    Record<string, Set<number>>
  >({});

  const { data, isLoading, error } = useEpisodeParquetData(episodeId, {
    downsample,
    limit: 5000,
  });

  const { data: cmpData } = useEpisodeParquetData(
    comparisonEpisodeId ?? null,
    { downsample, limit: 5000 },
  );

  // Auto-select interesting columns on first load
  const interestingColumns = useMemo(() => {
    if (!data) return [];
    return data.numeric_columns.filter((c) => !STRUCTURAL_COLUMNS.has(c));
  }, [data]);

  useEffect(() => {
    if (interestingColumns.length > 0 && selectedColumns === null) {
      setSelectedColumns(new Set(interestingColumns));
    }
  }, [interestingColumns]); // eslint-disable-line react-hooks/exhaustive-deps

  // Initialize visible dims for new columns
  useEffect(() => {
    if (!data || !selectedColumns) return;
    setVisibleDims((prev) => {
      const next = { ...prev };
      for (const colName of selectedColumns) {
        if (next[colName]) continue;
        const col = data.columns[colName];
        if (!col) continue;
        next[colName] = new Set(
          Array.from({ length: col.dimensions }, (_, i) => i),
        );
      }
      return next;
    });
  }, [data, selectedColumns]);

  const toggleColumn = useCallback((colName: string) => {
    setSelectedColumns((prev) => {
      if (!prev) return prev;
      const next = new Set(prev);
      if (next.has(colName)) next.delete(colName);
      else next.add(colName);
      return next;
    });
  }, []);

  const toggleDim = useCallback((colName: string, dim: number) => {
    setVisibleDims((prev) => {
      const colDims = new Set(prev[colName] ?? []);
      if (colDims.has(dim)) colDims.delete(dim);
      else colDims.add(dim);
      return { ...prev, [colName]: colDims };
    });
  }, []);

  // Build chart data per selected column
  const chartDataMap = useMemo(() => {
    if (!data || !selectedColumns) return {};
    const map: Record<string, ChartDatum[]> = {};
    for (const colName of selectedColumns) {
      map[colName] = buildChartData(data, colName);
    }
    return map;
  }, [data, selectedColumns]);

  const cmpChartDataMap = useMemo(() => {
    if (!cmpData || !selectedColumns) return {};
    const map: Record<string, ChartDatum[]> = {};
    for (const colName of selectedColumns) {
      map[colName] = buildChartData(cmpData, colName);
    }
    return map;
  }, [cmpData, selectedColumns]);

  const activeColumns = useMemo(
    () => (selectedColumns ? Array.from(selectedColumns) : []),
    [selectedColumns],
  );

  if (error) {
    return (
      <div className={cn("p-4 text-xs text-destructive", className)}>
        Failed to load data: {(error as Error).message}
      </div>
    );
  }

  if (isLoading || !data) {
    return (
      <div className={cn("p-3 space-y-2", className)}>
        <div className="h-3 w-32 bg-muted animate-pulse rounded" />
        <div className="h-[180px] bg-muted animate-pulse rounded-lg" />
        <div className="h-[180px] bg-muted animate-pulse rounded-lg" />
      </div>
    );
  }

  return (
    <div className={cn("space-y-2", className)}>
      {/* Info line */}
      <div className="text-[9px] text-muted-foreground tabular-nums font-mono">
        {data.returned_frames}/{data.total_frames} frames · {data.fps}Hz ·{" "}
        {interestingColumns.length} columns
      </div>

      {/* Column selector */}
      <div className="flex flex-wrap gap-x-2 gap-y-1">
        {interestingColumns.map((colName) => {
          const col = data.columns[colName];
          const dims = col?.dimensions ?? 0;
          const active = selectedColumns?.has(colName) ?? false;
          return (
            <button
              key={colName}
              type="button"
              onClick={() => toggleColumn(colName)}
              className={cn(
                "inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[10px] transition-colors",
                active
                  ? "bg-secondary text-foreground"
                  : "text-muted-foreground hover:text-foreground hover:bg-secondary/50",
              )}
            >
              <span
                className={cn(
                  "size-1.5 rounded-full shrink-0",
                  active ? "bg-emerald-500" : "bg-muted-foreground/40",
                )}
              />
              <span className="font-medium truncate max-w-[120px]">
                {colName}
              </span>
              {dims > 1 && (
                <Badge variant="inline">
                  {dims}
                </Badge>
              )}
            </button>
          );
        })}
      </div>

      {/* Charts */}
      <div className="space-y-2">
        {activeColumns.map((colName) => {
          const col = data.columns[colName];
          if (!col) return null;
          const chartData = chartDataMap[colName] ?? [];
          const cmpChartData = cmpChartDataMap[colName];
          return (
            <ColumnChart
              key={colName}
              title={colName}
              data={chartData}
              comparisonData={
                cmpChartData && cmpChartData.length > 0
                  ? cmpChartData
                  : undefined
              }
              dimensions={col.dimensions}
              visibleDims={
                visibleDims[colName] ??
                new Set(Array.from({ length: col.dimensions }, (_, i) => i))
              }
              onToggleDim={(dim) => toggleDim(colName, dim)}
              currentVideoTime={currentVideoTime}
              onSeekToTime={onSeekToTime}
            />
          );
        })}
        {activeColumns.length === 0 && (
          <p className="text-[10px] text-muted-foreground py-8 text-center">
            Select a column above to visualize
          </p>
        )}
      </div>
    </div>
  );
}
