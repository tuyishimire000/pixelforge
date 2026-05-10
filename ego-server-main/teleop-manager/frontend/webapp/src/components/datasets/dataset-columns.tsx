// Column definitions for the Datasets management DataTable.

import type { ColumnDef } from "@tanstack/react-table";
import type { TaskDatasetListItem } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { TimeAgo } from "@/components/ui/time-ago";
import { formatBytes, formatDuration } from "@/lib/format";
import { QC_FILTER_LABELS } from "@/lib/qc-filter";

const STATUS_CONFIG: Record<string, { label: string; className: string }> = {
  ready: { label: "Ready", className: "bg-emerald-500/10 text-emerald-600 border-emerald-500/20" },
  building: { label: "Building", className: "bg-blue-500/10 text-blue-600 border-blue-500/20" },
  syncing: { label: "Syncing", className: "bg-blue-500/10 text-blue-600 border-blue-500/20" },
  queued: { label: "Queued", className: "bg-amber-500/10 text-amber-600 border-amber-500/20" },
  failed: { label: "Failed", className: "bg-destructive/10 text-destructive border-destructive/20" },
};

export const datasetColumns: ColumnDef<TaskDatasetListItem, unknown>[] = [
  {
    accessorKey: "task_name",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Task" />
    ),
    cell: ({ row }) => (
      <span className="font-medium">{row.getValue("task_name")}</span>
    ),
  },
  {
    accessorKey: "status",
    header: "Status",
    cell: ({ row }) => {
      const status = row.getValue<string | null>("status");
      if (!status) {
        return (
          <span className="text-xs text-muted-foreground">No dataset</span>
        );
      }
      const config = STATUS_CONFIG[status] ?? { label: status, className: "" };
      return (
        <Badge variant="chip" className={config.className}>
          {config.label}
        </Badge>
      );
    },
  },
  {
    id: "qc_filter",
    accessorFn: (row) => row.qc_filter_used,
    header: "Filter",
    cell: ({ row }) => {
      const filter = row.original.qc_filter_used;
      if (!filter) return <span className="text-muted-foreground">-</span>;
      return (
        <span className="text-xs text-muted-foreground">
          {QC_FILTER_LABELS[filter] ?? filter}
        </span>
      );
    },
  },
  {
    id: "version",
    accessorKey: "version",
    header: "Ver",
    cell: ({ row }) =>
      row.original.version > 0 ? (
        <span className="text-muted-foreground tabular-nums">v{row.original.version}</span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
  },
  {
    accessorKey: "total_episodes",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Episodes" />
    ),
    cell: ({ row }) => {
      const val = row.getValue<number>("total_episodes");
      return val > 0 ? (
        <span className="tabular-nums">{val.toLocaleString()}</span>
      ) : (
        <span className="text-muted-foreground">-</span>
      );
    },
  },
  {
    accessorKey: "total_frames",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Frames" />
    ),
    cell: ({ row }) => {
      const val = row.getValue<number>("total_frames");
      return val > 0 ? (
        <span className="tabular-nums">{val.toLocaleString()}</span>
      ) : (
        <span className="text-muted-foreground">-</span>
      );
    },
  },
  {
    id: "duration",
    accessorFn: (row) => row.total_duration_secs,
    header: "Duration",
    cell: ({ row }) => (
      <span className="text-muted-foreground">{formatDuration(row.original.total_duration_secs)}</span>
    ),
  },
  {
    id: "size",
    accessorFn: (row) => row.total_bytes,
    header: "Size",
    cell: ({ row }) => (
      <span className="text-muted-foreground">
        {row.original.total_bytes != null ? formatBytes(row.original.total_bytes) : "-"}
      </span>
    ),
  },
  {
    id: "showcase",
    accessorFn: (row) => row.is_showcase,
    header: "Showcase",
    cell: ({ row }) =>
      row.original.is_showcase ? (
        <Badge variant="chip" className="bg-highlight-soft text-highlight border-highlight/20">
          Showcase
        </Badge>
      ) : null,
  },
  {
    id: "s3_prefix",
    accessorFn: (row) => row.s3_prefix,
    header: "Path",
    cell: ({ row }) =>
      row.original.s3_prefix ? (
        <span className="text-xs text-muted-foreground font-mono truncate max-w-[200px] block">
          {row.original.s3_prefix}
        </span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
  },
  {
    accessorKey: "last_synced_at",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Last Synced" />
    ),
    cell: ({ row }) => {
      const val = row.getValue<string | null>("last_synced_at");
      return val ? (
        <TimeAgo date={val} className="text-muted-foreground text-sm" />
      ) : (
        <span className="text-muted-foreground">-</span>
      );
    },
  },
];
