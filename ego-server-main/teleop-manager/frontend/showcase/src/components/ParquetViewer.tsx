"use client";

/**
 * ParquetViewer — generic Parquet data visualizer for the showcase app.
 *
 * Self-contained: fetches data via the showcase API proxy, uses Recharts for
 * charts, plain HTML + Tailwind for controls. No shadcn Tabs/Checkbox/Table deps.
 *
 * Works with any LeRobot dataset — auto-discovers numeric columns.
 */

import { useState, useMemo, useCallback, useEffect } from "react";
import type { CSSProperties } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
  ResponsiveContainer,
} from "recharts";
import { cn } from "@/lib/utils";
import { Card } from "@/components/ui/card";
import { useIsMobile } from "@/hooks/use-mobile";

// ─── Types ───────────────────────────────────────────────────────────────────

interface ParquetViewerProps {
  datasetId: string;
  episodeId: string;
  currentVideoTime?: number;
  onSeekToTime?: (seconds: number) => void;
  className?: string;
}

interface ParquetColumnData {
  type: string;
  dimensions: number;
  data: number[] | number[][];
}

interface ParquetDataResponse {
  episode_id: string;
  total_frames: number;
  fps: number;
  returned_frames: number;
  offset: number;
  columns: Record<string, ParquetColumnData>;
  column_names: string[];
  numeric_columns: string[];
}

// ─── Constants ───────────────────────────────────────────────────────────────

const PALETTE = [
  "#3b82f6", "#6366f1", "#8b5cf6", "#06b6d4",
  "#10b981", "#14b8a6", "#f97316", "#ef4444",
  "#ec4899", "#84cc16", "#f59e0b", "#64748b",
] as const;

const STRUCTURAL_COLUMNS = new Set([
  "timestamp", "frame_index", "episode_index",
  "index", "task_index", "next.done",
]);


// ─── Recharts theme ─────────────────────────────────────────────────────────

const TOOLTIP_STYLE: CSSProperties = {
  fontSize: 10,
  padding: "6px 10px",
  backgroundColor: "var(--popover)",
  borderColor: "var(--border)",
  borderRadius: 8,
  color: "var(--popover-foreground)",
  backdropFilter: "blur(12px)",
  boxShadow: "0 4px 12px rgba(0,0,0,0.15)",
};

const TOOLTIP_WRAPPER: CSSProperties = { zIndex: 50 };

const AXIS_TICK = { fontSize: 9, fill: "var(--muted-foreground)" };

const GRID_STYLE = { stroke: "var(--border)" };

// ─── Dimension labels ───────────────────────────────────────────────────────

const ARM_COLUMNS = new Set(["observation.state", "action"]);

const JOINT_NAMES_7 = ["J1", "J2", "J3", "J4", "J5", "J6", "Grip"];

function dimLabel(columnName: string, dimIdx: number, totalDims: number): string {
  if (!ARM_COLUMNS.has(columnName)) return `d${dimIdx}`;

  if (totalDims === 7) {
    return JOINT_NAMES_7[dimIdx] ?? `d${dimIdx}`;
  }

  if (totalDims === 14) {
    if (dimIdx < 7) return `L.${JOINT_NAMES_7[dimIdx] ?? dimIdx}`;
    return `R.${JOINT_NAMES_7[dimIdx - 7] ?? (dimIdx - 7)}`;
  }

  return `d${dimIdx}`;
}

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

// ─── Data fetching ───────────────────────────────────────────────────────────

function useParquetData(
  datasetId: string,
  episodeId: string,
  downsample: number,
) {
  const [data, setData] = useState<ParquetDataResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    const params = new URLSearchParams({
      dataset_id: datasetId,
      episode_id: episodeId,
      downsample: String(downsample),
      limit: "5000",
    });

    fetch(`/api/teleop/parquet?${params}`)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((json) => {
        if (!cancelled) setData(json);
      })
      .catch((err) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => { cancelled = true; };
  }, [datasetId, episodeId, downsample]);

  return { data, loading, error };
}

// ─── Chart data builder ──────────────────────────────────────────────────────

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
  if (!col?.data?.length) return [];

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

// ─── Dimension toggle button ─────────────────────────────────────────────────

function DimToggle({
  dimIdx,
  totalDims,
  columnName,
  active,
  onToggle,
}: {
  dimIdx: number;
  totalDims: number;
  columnName: string;
  active: boolean;
  onToggle: () => void;
}) {
  const color = PALETTE[dimIdx % PALETTE.length];
  return (
    <button
      type="button"
      onClick={onToggle}
      className={cn(
        "inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[9px] font-mono font-medium transition-colors",
        active ? "" : "opacity-35 hover:opacity-60",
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
      {dimLabel(columnName, dimIdx, totalDims)}
    </button>
  );
}

// ─── Column chart ────────────────────────────────────────────────────────────

function ColumnChart({
  title,
  data,
  dimensions,
  visibleDims,
  onToggleDim,
  currentVideoTime,
  onSeekToTime,
  hideDimToggles,
}: {
  title: string;
  data: ChartDatum[];
  dimensions: number;
  visibleDims: Set<number>;
  onToggleDim: (dim: number) => void;
  currentVideoTime?: number;
  onSeekToTime?: (seconds: number) => void;
  hideDimToggles?: boolean;
}) {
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

  const groups = armGroups(title, dimensions);

  return (
    <Card className="p-3 !gap-2">
      <div className="flex items-center justify-between gap-2 px-0">
        <h4 className="text-xs font-medium text-muted-foreground truncate">
          {title}
        </h4>
        <span className="text-[9px] text-muted-foreground shrink-0 font-mono">
          {ARM_COLUMNS.has(title) && dimensions === 14
            ? "bimanual"
            : ARM_COLUMNS.has(title) && dimensions === 7
              ? "single arm"
              : `${dimensions}d`}
        </span>
      </div>

      <ResponsiveContainer width="100%" height={180}>
        <LineChart
          data={data}
          onClick={handleClick}
          margin={{ top: 4, right: 8, bottom: 4, left: 0 }}
        >
          <CartesianGrid strokeDasharray="3 3" opacity={0.15} {...GRID_STYLE} />
          <XAxis
            dataKey="time"
            type="number"
            domain={["dataMin", "dataMax"]}
            tick={AXIS_TICK}
            tickFormatter={(v: number) => `${v.toFixed(1)}s`}
          />
          <YAxis tick={AXIS_TICK} width={40} domain={["dataMin", "dataMax"]} />
          <Tooltip
            contentStyle={TOOLTIP_STYLE}
            wrapperStyle={TOOLTIP_WRAPPER}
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
        </LineChart>
      </ResponsiveContainer>

      {/* Dimension toggles */}
      {dimensions > 1 && !hideDimToggles && (() => {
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
                    return (
                      <DimToggle
                        key={i}
                        dimIdx={i}
                        totalDims={dimensions}
                        columnName={title}
                        active={visibleDims.has(i)}
                        onToggle={() => onToggleDim(i)}
                      />
                    );
                  })}
                </div>
              ))}
            </div>
          );
        }
        return (
          <div className="flex flex-wrap gap-1">
            {Array.from({ length: dimensions }, (_, i) => (
              <DimToggle
                key={i}
                dimIdx={i}
                totalDims={dimensions}
                columnName={title}
                active={visibleDims.has(i)}
                onToggle={() => onToggleDim(i)}
              />
            ))}
          </div>
        );
      })()}
    </Card>
  );
}

// ─── Main component ──────────────────────────────────────────────────────────

export default function ParquetViewer({
  datasetId,
  episodeId,
  currentVideoTime,
  onSeekToTime,
  className,
}: ParquetViewerProps) {
  const isMobile = useIsMobile();
  const downsample = 2;
  const [selectedColumns, setSelectedColumns] = useState<Set<string> | null>(null);
  const [visibleDims, setVisibleDims] = useState<Record<string, Set<number>>>({});

  const { data, loading, error } = useParquetData(datasetId, episodeId, downsample);

  // Auto-select interesting columns
  const interestingColumns = useMemo(() => {
    if (!data) return [];
    return data.numeric_columns.filter((c) => !STRUCTURAL_COLUMNS.has(c));
  }, [data]);

  useEffect(() => {
    if (interestingColumns.length > 0 && selectedColumns === null) {
      setSelectedColumns(new Set(interestingColumns));
    }
  }, [interestingColumns]); // eslint-disable-line react-hooks/exhaustive-deps

  // Init visible dims
  useEffect(() => {
    if (!data || !selectedColumns) return;
    setVisibleDims((prev) => {
      const next = { ...prev };
      for (const colName of selectedColumns) {
        if (next[colName]) continue;
        const col = data.columns[colName];
        if (!col) continue;
        next[colName] = new Set(Array.from({ length: col.dimensions }, (_, i) => i));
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

  const chartDataMap = useMemo(() => {
    if (!data || !selectedColumns) return {};
    const map: Record<string, ChartDatum[]> = {};
    for (const colName of selectedColumns) {
      map[colName] = buildChartData(data, colName);
    }
    return map;
  }, [data, selectedColumns]);

  const activeColumns = useMemo(
    () => (selectedColumns ? Array.from(selectedColumns) : []),
    [selectedColumns],
  );

  if (error) {
    return (
      <div className={cn("p-3 text-xs text-red-400", className)}>
        Failed to load telemetry: {error}
      </div>
    );
  }

  if (loading || !data) {
    return (
      <div className={cn("p-3 space-y-2", className)}>
        <div className="h-3 w-32 bg-white/5 animate-pulse rounded" />
        <div className="h-[180px] bg-white/5 animate-pulse rounded-lg" />
      </div>
    );
  }

  return (
    <div className={cn("space-y-2", className)}>
      {/* Info */}
      <div className="text-[9px] text-muted-foreground tabular-nums font-mono">
        {data.returned_frames}/{data.total_frames} frames · {data.fps}Hz · {interestingColumns.length} columns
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
                "inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[10px] transition-colors select-none",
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
              <span className="font-medium truncate max-w-[120px]">{colName}</span>
              {dims > 1 && (
                <span className="text-[8px] text-muted-foreground font-mono">[{dims}]</span>
              )}
            </button>
          );
        })}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {activeColumns.map((colName) => {
          const col = data.columns[colName];
          if (!col) return null;
          return (
            <ColumnChart
              key={colName}
              title={colName}
              data={chartDataMap[colName] ?? []}
              dimensions={col.dimensions}
              visibleDims={
                visibleDims[colName] ??
                new Set(Array.from({ length: col.dimensions }, (_, i) => i))
              }
              onToggleDim={(dim) => toggleDim(colName, dim)}
              currentVideoTime={currentVideoTime}
              onSeekToTime={onSeekToTime}
              hideDimToggles={isMobile}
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
