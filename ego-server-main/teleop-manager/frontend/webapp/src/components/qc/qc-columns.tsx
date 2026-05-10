// Column definitions for the QC review queue table.

import type { ColumnDef } from "@tanstack/react-table";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import type { QcResult, QcStatus } from "@/lib/types";
import { cn } from "@/lib/utils";
import { TimeAgo } from "@/components/ui/time-ago";

const STATUS_STYLES: Record<QcStatus, string> = {
  pending: "bg-muted text-muted-foreground", // pre-upload, hidden from QC views
  needs_review: "bg-info-soft text-info",
  flagged: "bg-warning-soft text-warning",
  approved: "bg-success-soft text-success",
  rejected: "bg-destructive-soft text-destructive",
  discarded: "bg-muted text-muted-foreground",
};

const STATUS_LABELS: Record<QcStatus, string> = {
  pending: "Pending",
  needs_review: "Needs Review",
  flagged: "Flagged",
  approved: "Approved",
  rejected: "Rejected",
  discarded: "Discarded",
};

export function getQcColumns(batchMode: boolean): ColumnDef<QcResult, unknown>[] {
  const cols: ColumnDef<QcResult, unknown>[] = [];

  if (batchMode) {
    cols.push({
      id: "select",
      header: ({ table }) => (
        <Checkbox
          checked={
            table.getIsAllPageRowsSelected() ||
            (table.getIsSomePageRowsSelected() && "indeterminate")
          }
          onCheckedChange={(value) => table.toggleAllPageRowsSelected(!!value)}
          aria-label="Select all"
        />
      ),
      cell: ({ row }) => (
        <Checkbox
          checked={row.getIsSelected()}
          onCheckedChange={(value) => row.toggleSelected(!!value)}
          aria-label="Select row"
          onClick={(e) => e.stopPropagation()}
        />
      ),
      enableSorting: false,
      enableHiding: false,
      size: 40,
    });
  }

  cols.push(
    {
      id: "collection",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Collection" />
      ),
      accessorFn: (row) => row.collection_name,
      cell: ({ row }) => {
        const name = row.original.collection_name;
        if (!name) return <span className="text-muted-foreground">--</span>;
        return (
          <span className="text-xs truncate max-w-[120px] block" title={name}>
            {name}
          </span>
        );
      },
    },
    {
      id: "episode_index",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Ep #" />
      ),
      accessorFn: (row) => row.episode_index,
      cell: ({ row }) => {
        const idx = row.original.episode_index;
        if (idx == null) return <span className="text-muted-foreground">--</span>;
        return <span className="font-mono text-xs tabular-nums">{idx}</span>;
      },
    },
    {
      accessorKey: "status",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Status" />
      ),
      cell: ({ row }) => {
        const status = row.original.status;
        return (
          <Badge
            variant="inline"
            className={cn(STATUS_STYLES[status])}
          >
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
      accessorKey: "hz_variance",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Sample Rate" />
      ),
      cell: ({ row }) => {
        const val = row.original.hz_variance;
        if (val == null) return <span className="text-muted-foreground">--</span>;
        const isBad = val < 15 || val > 120;
        return (
          <span className={cn("tabular-nums", isBad && "text-warning font-medium")}>
            {val.toFixed(1)} Hz
          </span>
        );
      },
    },
    {
      accessorKey: "alignment_score",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Alignment" />
      ),
      cell: ({ row }) => {
        const val = row.original.alignment_score;
        if (val == null) return <span className="text-muted-foreground">--</span>;
        const isLow = val < 0.8;
        return (
          <span className={cn("tabular-nums", isLow && "text-destructive font-medium")}>
            {(val * 100).toFixed(1)}%
          </span>
        );
      },
    },
    {
      accessorKey: "mean_jerk",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Mean Jerk" />
      ),
      cell: ({ row }) => {
        const val = row.original.mean_jerk;
        if (val == null) return <span className="text-muted-foreground">--</span>;
        return (
          <span className="tabular-nums">
            {val.toFixed(2)}
          </span>
        );
      },
    },
    {
      accessorKey: "mean_action_norm",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Action Mag" />
      ),
      cell: ({ row }) => {
        const val = row.original.mean_action_norm;
        if (val == null) return <span className="text-muted-foreground">--</span>;
        return (
          <span className="tabular-nums">
            {val.toFixed(2)}
          </span>
        );
      },
    },
    {
      accessorKey: "auto_checked_at",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Auto-checked" />
      ),
      cell: ({ row }) => (
        <TimeAgo date={row.original.auto_checked_at} className="text-muted-foreground text-xs" />
      ),
    }
  );

  return cols;
}
