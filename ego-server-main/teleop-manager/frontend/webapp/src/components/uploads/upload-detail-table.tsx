// Episode upload detail table with retry capability.

import { type ColumnDef } from "@tanstack/react-table";
import { RefreshCw, Loader2, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { DataTable } from "@/components/data-table/data-table";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useUploads, useRetryUpload, useDeleteUpload } from "@/lib/api/uploads";
import { formatBytes, formatSpeed } from "@/lib/format";
import type { Upload, UploadStatus } from "@/lib/types";

// ---- Status badge styling ----

const STATUS_BADGE_CLASS: Record<UploadStatus, string> = {
  pending: "bg-muted-foreground/20 text-muted-foreground",
  uploading: "bg-blue-500/20 text-blue-600 dark:text-blue-400",
  completed: "bg-green-500/20 text-green-600 dark:text-green-400",
  failed: "bg-destructive/20 text-destructive",
} as Record<string, string>;

// ---- Props ----

interface UploadDetailTableProps {
  stationId: string;
  statusFilter?: string | null;
}

// ---- Component ----

export function UploadDetailTable({
  stationId,
  statusFilter,
}: UploadDetailTableProps) {
  const { data: uploads, isLoading } = useUploads(
    stationId,
    statusFilter && statusFilter !== "all" ? statusFilter : null
  );
  const retryMutation = useRetryUpload();
  const deleteMutation = useDeleteUpload();

  function handleRetry(uploadId: string) {
    retryMutation.mutate(uploadId, {
      onSuccess: () => {
        toast.success("Upload queued for retry");
      },
      onError: (error) => {
        toast.error(error.message || "Failed to retry upload");
      },
    });
  }

  function handleDelete(uploadId: string) {
    deleteMutation.mutate(uploadId, {
      onSuccess: () => {
        toast.success("Failed upload removed");
      },
      onError: (error) => {
        toast.error(error.message || "Failed to delete upload");
      },
    });
  }

  const columns: ColumnDef<Upload, unknown>[] = [
    {
      accessorKey: "episode_id",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Episode" />
      ),
      cell: ({ row }) => {
        const id = row.original.episode_id;
        return (
          <span className="font-mono text-xs" title={id}>
            {id.slice(0, 12)}
          </span>
        );
      },
    },
    {
      accessorKey: "status",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Status" />
      ),
      cell: ({ row }) => {
        const status = row.original.status as UploadStatus;
        return (
          <Badge
            variant="chip"
            className={STATUS_BADGE_CLASS[status] ?? ""}
          >
            {status}
          </Badge>
        );
      },
    },
    {
      id: "progress",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Progress" />
      ),
      accessorFn: (row) => row.transferred_bytes ?? 0,
      cell: ({ row }) => {
        const transferred = row.original.transferred_bytes;
        const total = row.original.total_bytes;
        return (
          <span className="text-xs text-muted-foreground tabular-nums">
            {formatBytes(transferred)} / {formatBytes(total)}
          </span>
        );
      },
    },
    {
      accessorKey: "transfer_speed_bps",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Speed" />
      ),
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground tabular-nums">
          {formatSpeed(row.original.transfer_speed_bps)}
        </span>
      ),
    },
    {
      accessorKey: "attempt_count",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Attempts" />
      ),
      cell: ({ row }) => (
        <span className="text-xs tabular-nums">
          {row.original.attempt_count}
        </span>
      ),
    },
    {
      accessorKey: "error_message",
      header: "Error",
      cell: ({ row }) => {
        const error = row.original.error_message;
        if (!error) return <span className="text-xs text-muted-foreground">-</span>;
        const truncated = error.length > 40 ? error.slice(0, 40) + "..." : error;
        return (
          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="text-xs text-destructive cursor-help max-w-[200px] truncate block">
                  {truncated}
                </span>
              </TooltipTrigger>
              <TooltipContent className="max-w-sm">
                <p className="text-xs whitespace-pre-wrap">{error}</p>
              </TooltipContent>
            </Tooltip>
          </TooltipProvider>
        );
      },
    },
    {
      id: "actions",
      header: "",
      cell: ({ row }) => {
        const upload = row.original;
        if (upload.status !== "failed") return null;
        const isRetrying =
          retryMutation.isPending &&
          retryMutation.variables === upload.id;
        const isDeleting =
          deleteMutation.isPending &&
          deleteMutation.variables === upload.id;
        return (
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon-xs"
              onClick={(e) => {
                e.stopPropagation();
                handleRetry(upload.id);
              }}
              disabled={isRetrying || isDeleting}
              title="Retry upload"
            >
              {isRetrying ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <RefreshCw className="size-3" />
              )}
            </Button>
            <Button
              variant="ghost"
              size="icon-xs"
              onClick={(e) => {
                e.stopPropagation();
                handleDelete(upload.id);
              }}
              disabled={isRetrying || isDeleting}
              title="Delete failed upload"
              className="text-destructive hover:text-destructive"
            >
              {isDeleting ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <Trash2 className="size-3" />
              )}
            </Button>
          </div>
        );
      },
    },
  ];

  return (
    <DataTable
      columns={columns}
      data={uploads ?? []}
      isLoading={isLoading}
      filterColumn="episode_id"
      filterPlaceholder="Filter by episode..."
    />
  );
}
