// Ego dataset detail: episode table with QC badges, duration, and metadata.

import { useMemo, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import { CheckCircle, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useEgoDataset, useEgoEpisodes, useUpdateEgoDataset } from "@/lib/api/ego";
import type { EgoEpisode } from "@/lib/types";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table/data-table";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { toast } from "sonner";
import { EgoPipelineCompact } from "@/components/ego-pipeline-indicator";

// ---- Helpers ----

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function formatBytes(bytes: number): string {
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}

// ---- Columns ----

function getEgoEpisodeColumns(): ColumnDef<EgoEpisode, unknown>[] {
  return [
    {
      accessorFn: (row) => row.session_name || row.filename,
      id: "name",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Name" />
      ),
      cell: ({ row }) => (
        <span className="font-medium text-sm truncate max-w-[240px] block">
          {row.original.session_name || row.original.filename}
        </span>
      ),
    },
    {
      accessorKey: "duration_s",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Duration" />
      ),
      cell: ({ row }) => (
        <span className="tabular-nums text-muted-foreground">
          {formatDuration(row.original.duration_s)}
        </span>
      ),
    },
    {
      accessorKey: "frame_count",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Frames" />
      ),
      cell: ({ row }) => (
        <span className="tabular-nums text-muted-foreground">
          {row.original.frame_count.toLocaleString()}
        </span>
      ),
    },
    {
      accessorFn: (row) =>
        row.resolution_w && row.resolution_h
          ? `${row.resolution_w}x${row.resolution_h}`
          : null,
      id: "resolution",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Resolution" />
      ),
      cell: ({ row }) => {
        const ep = row.original;
        if (!ep.resolution_w || !ep.resolution_h)
          return <span className="text-muted-foreground">--</span>;
        return (
          <span className="tabular-nums text-muted-foreground">
            {ep.resolution_w}x{ep.resolution_h}
          </span>
        );
      },
    },
    {
      accessorKey: "file_size_bytes",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Size" />
      ),
      cell: ({ row }) => {
        const bytes = row.original.file_size_bytes;
        if (!bytes) return <span className="text-muted-foreground">--</span>;
        return (
          <span className="tabular-nums text-muted-foreground">
            {formatBytes(bytes)}
          </span>
        );
      },
    },
    {
      id: "streams",
      header: "Streams",
      enableSorting: false,
      cell: ({ row }) => {
        const ep = row.original;
        return (
          <div className="flex gap-1">
            {ep.has_depth && (
              <Badge variant="outline" className="text-[10px] px-1.5">depth</Badge>
            )}
            {ep.has_imu && (
              <Badge variant="outline" className="text-[10px] px-1.5">imu</Badge>
            )}
            {ep.proxy_video_key && (
              <Badge variant="outline" className="text-[10px] px-1.5">video</Badge>
            )}
          </div>
        );
      },
    },
    {
      id: "pipeline",
      header: "Pipeline",
      enableSorting: false,
      cell: ({ row }) => <EgoPipelineCompact episode={row.original} />,
    },
  ];
}

// ---- Page ----

export function EgoDatasetDetailPage() {
  const { datasetId } = useParams<{ datasetId: string }>();
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState<string>("all_status");

  const { data: dataset, isLoading: datasetLoading } = useEgoDataset(datasetId ?? null);
  const updateDataset = useUpdateEgoDataset(datasetId ?? null);
  const {
    data: episodes,
    isLoading: episodesLoading,
    isError: episodesError,
    error: episodesQueryError,
  } = useEgoEpisodes(
    datasetId ?? null,
    statusFilter === "all_status" ? undefined : statusFilter,
  );

  useBreadcrumb(
    dataset
      ? [{ label: "Ego Data", href: "/ego" }, { label: dataset.name }]
      : [{ label: "Ego Data", href: "/ego" }],
  );

  const columns = useMemo(() => getEgoEpisodeColumns(), []);

  const statusCounts = useMemo(() => {
    if (!episodes) return {};
    const counts: Record<string, number> = {};
    for (const ep of episodes) {
      counts[ep.status] = (counts[ep.status] ?? 0) + 1;
    }
    return counts;
  }, [episodes]);

  if (datasetLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-6 w-48" />
        <div className="space-y-2">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-12 w-full" />
          ))}
        </div>
      </div>
    );
  }

  if (!dataset) {
    return (
      <div className="flex flex-col items-center justify-center h-[50vh] gap-3 text-muted-foreground">
        <span>Dataset not found.</span>
        <Button variant="outline" asChild>
          <Link to="/ego">Back</Link>
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center gap-3">
        <div>
          <h1 className="text-2xl font-serif font-bold">{dataset.name}</h1>
          <p className="text-muted-foreground mt-0.5 text-sm">
            {dataset.episode_count} episodes
            {dataset.device_id && ` · ${dataset.device_id}`}
            {dataset.description && ` · ${dataset.description}`}
          </p>
        </div>
        <div className="ml-auto flex items-center gap-2">
          {dataset.status !== "approved" && (
            <Button
              size="sm"
              onClick={() =>
                updateDataset.mutate(
                  { status: "approved" },
                  {
                    onSuccess: () =>
                      toast.success("Dataset approved"),
                    onError: (e) => toast.error(e.message),
                  }
                )
              }
              disabled={updateDataset.isPending}
            >
              {updateDataset.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <CheckCircle className="size-4" />
              )}
              Approve for processing
            </Button>
          )}
          <Badge
            variant={
              dataset.status === "approved"
                ? "default"
                : dataset.status === "active"
                  ? "secondary"
                  : "outline"
            }
          >
            {dataset.status}
          </Badge>
        </div>
      </div>

      {/* Tags */}
      {dataset.tags && dataset.tags.length > 0 && (
        <div className="flex gap-2 flex-wrap">
          {dataset.tags.map((tag) => (
            <Badge key={tag} variant="secondary">{tag}</Badge>
          ))}
        </div>
      )}

      {/* Filter bar */}
      <div className="flex items-center gap-4 flex-wrap">
        <Select value={statusFilter} onValueChange={setStatusFilter}>
          <SelectTrigger className="w-[180px]">
            <SelectValue placeholder="Filter by status" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all_status">All statuses</SelectItem>
            <SelectItem value="uploading">Uploading</SelectItem>
            <SelectItem value="uploaded">Uploaded</SelectItem>
            <SelectItem value="processing">Processing</SelectItem>
            <SelectItem value="processed">Processed</SelectItem>
            <SelectItem value="failed">Failed</SelectItem>
          </SelectContent>
        </Select>

        <div className="flex gap-3 text-xs text-muted-foreground flex-wrap">
          {Object.entries(statusCounts).map(([status, count]) => (
            <span key={status} className="capitalize">{status}: {count}</span>
          ))}
        </div>
      </div>

      {/* Episode table */}
      {episodesError ? (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-6 text-sm text-destructive">
          Failed to load episodes: {episodesQueryError.message}
        </div>
      ) : (
        <DataTable
          columns={columns}
          data={episodes ?? []}
          isLoading={episodesLoading}
          onRowClick={(ep) => navigate(`/ego/episodes/${ep.id}`)}
          pageSize={50}
        />
      )}
    </div>
  );
}
