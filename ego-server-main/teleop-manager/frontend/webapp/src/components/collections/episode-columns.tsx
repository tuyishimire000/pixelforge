// Column definitions for the episodes table on the collection detail page.

import type { ColumnDef } from "@tanstack/react-table";
import { Badge } from "@/components/ui/badge";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { TimeAgo } from "@/components/ui/time-ago";
import { formatDuration } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Episode, EpisodeStatus } from "@/lib/types";

const STATUS_STYLES: Record<EpisodeStatus, string> = {
  recording: "bg-highlight-soft text-highlight",
  finalizing: "bg-info-soft text-info",
  completed: "bg-success-soft text-success",
  discarded: "bg-muted text-muted-foreground",
  flagged: "bg-warning-soft text-warning",
};

const STATUS_LABELS: Record<EpisodeStatus, string> = {
  recording: "Recording",
  finalizing: "Finalizing",
  completed: "Completed",
  discarded: "Discarded",
  flagged: "Flagged",
};

export function getEpisodeColumns(): ColumnDef<Episode, unknown>[] {
  return [
    {
      id: "episode_index",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Ep #" />
      ),
      accessorKey: "episode_index",
      cell: ({ row }) => (
        <span className="font-mono text-xs tabular-nums">
          {row.original.episode_index}
        </span>
      ),
    },
    {
      accessorKey: "status",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Status" />
      ),
      cell: ({ row }) => {
        const status = row.original.status;
        return (
          <Badge variant="inline" className={cn(STATUS_STYLES[status])}>
            {STATUS_LABELS[status]}
          </Badge>
        );
      },
      filterFn: (row, _id, filterValue) => {
        if (!filterValue || filterValue === "all") return true;
        return row.original.status === filterValue;
      },
    },
    {
      accessorKey: "frame_count",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Frames" />
      ),
      cell: ({ row }) => {
        const val = row.original.frame_count;
        if (!val) return <span className="text-muted-foreground">--</span>;
        return <span className="tabular-nums">{val.toLocaleString()}</span>;
      },
    },
    {
      accessorKey: "duration_secs",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Duration" />
      ),
      cell: ({ row }) => {
        const val = row.original.duration_secs;
        if (!val) return <span className="text-muted-foreground">--</span>;
        return <span className="tabular-nums">{formatDuration(val)}</span>;
      },
    },
    {
      id: "cameras",
      header: "Cameras",
      cell: ({ row }) => {
        const config = row.original.camera_config;
        if (!config || config.length === 0)
          return <span className="text-muted-foreground">--</span>;
        const types = config.map((c) => (c.type as string) ?? "unknown");
        const unique = [...new Set(types)];
        return (
          <span className="text-xs text-muted-foreground">
            {config.length} cam{config.length !== 1 ? "s" : ""}
            <span className="ml-1 opacity-70">({unique.join(", ")})</span>
          </span>
        );
      },
      enableSorting: false,
    },
    {
      accessorKey: "quality_score",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Quality" />
      ),
      cell: ({ row }) => {
        const val = row.original.quality_score;
        if (val == null)
          return <span className="text-muted-foreground">--</span>;
        const isLow = val < 0.5;
        return (
          <span
            className={cn(
              "tabular-nums",
              isLow && "text-warning font-medium",
            )}
          >
            {(val * 100).toFixed(0)}%
          </span>
        );
      },
    },
    {
      accessorKey: "created_at",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Recorded" />
      ),
      cell: ({ row }) => (
        <TimeAgo
          date={row.original.created_at}
          className="text-muted-foreground text-xs"
        />
      ),
    },
  ];
}
