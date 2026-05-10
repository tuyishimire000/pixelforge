import type React from "react";

// Shared chart constants and formatting for data-explorer and QC visualizations.

/** 12-color palette for chart lines. */
export const CHART_PALETTE = [
  "#3b82f6", "#6366f1", "#8b5cf6", "#06b6d4", "#10b981", "#14b8a6",
  "#f97316", "#ef4444", "#ec4899", "#84cc16", "#f59e0b", "#64748b",
] as const;

/** QC status to color for scatter points and donut slices. */
export const QC_STATUS_COLORS: Record<string, string> = {
  approved: "#34c759",
  flagged: "#ff9f0a",
  needs_review: "#5ac8fa",
  rejected: "#ff3b30",
  pending: "#8e8e93",
  discarded: "#636366",
};

/** Metric display config. */
export type MetricKey =
  | "duration_secs"
  | "mean_jerk"
  | "mean_action_norm"
  | "alignment_score";

export const METRIC_CONFIG: Record<
  MetricKey,
  { label: string; unit: string; format: (v: number) => string }
> = {
  duration_secs: {
    label: "Duration",
    unit: "s",
    format: (v) => `${v.toFixed(1)}s`,
  },
  mean_jerk: {
    label: "Mean Jerk",
    unit: "",
    format: (v) => v.toFixed(3),
  },
  mean_action_norm: {
    label: "Action Magnitude",
    unit: "",
    format: (v) => v.toFixed(3),
  },
  alignment_score: {
    label: "Alignment",
    unit: "",
    format: (v) => `${(v * 100).toFixed(1)}%`,
  },
};

export const METRIC_KEYS = Object.keys(METRIC_CONFIG) as MetricKey[];

/** Shared recharts tooltip + axis styles that respect light/dark theme. */
export const RECHARTS_TOOLTIP_STYLE: React.CSSProperties = {
  fontSize: 10,
  padding: "6px 10px",
  backgroundColor: "var(--popover)",
  borderColor: "var(--border)",
  borderRadius: 8,
  color: "var(--popover-foreground)",
  backdropFilter: "blur(12px)",
  boxShadow: "0 4px 12px rgba(0,0,0,0.15)",
};

export const RECHARTS_TOOLTIP_WRAPPER: React.CSSProperties = {
  zIndex: 50,
};

export const RECHARTS_AXIS_TICK = {
  fontSize: 9,
  fill: "var(--muted-foreground)",
};

export const RECHARTS_GRID_STYLE = {
  stroke: "var(--border)",
};
