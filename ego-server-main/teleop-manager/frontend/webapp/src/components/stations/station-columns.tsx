import type { ColumnDef } from "@tanstack/react-table";
import type { Station } from "@/lib/types";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { StatusDot, resolveStatus } from "@/components/stations/status-dot";
import { Badge } from "@/components/ui/badge";
import { TimeAgo } from "@/components/ui/time-ago";
import { ArrowUpFromLine, User, Cable, ClipboardList } from "lucide-react";

function typeLabel(type: string): string {
  return type === "bimanual" ? "Bimanual" : type === "teleop" ? "Teleop" : "Single Arm";
}

/** Build a Facility column that resolves names from a lookup map. */
export function facilityColumn(
  facilityNames: Map<string, string>,
): ColumnDef<Station, unknown> {
  return {
    id: "facility",
    accessorKey: "facility_id",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Facility" />
    ),
    cell: ({ row }) => {
      const fid = row.original.facility_id;
      if (!fid) return <span className="text-muted-foreground">-</span>;
      const name = facilityNames.get(fid);
      return <span className="text-sm">{name ?? fid.slice(0, 8)}</span>;
    },
    enableSorting: false,
  };
}

export interface StationCollectionInfo {
  collectionName: string | null;
  taskName: string;
  completedEpisodes: number;
  targetEpisodes: number;
  status: string;
}

/** Build a Task / Collection column that resolves from a station→collection lookup. */
export function taskCollectionColumn(
  stationCollections: Map<string, StationCollectionInfo>,
): ColumnDef<Station, unknown> {
  return {
    id: "task",
    header: "Task / Collection",
    cell: ({ row }) => {
      const info = stationCollections.get(row.original.id);
      if (!info) return <span className="text-muted-foreground text-sm">-</span>;
      return (
        <div className="flex flex-col gap-0.5">
          <span className="inline-flex items-center gap-1 text-sm font-medium">
            <ClipboardList className="size-3 text-muted-foreground" />
            {info.taskName}
          </span>
          <span className="text-xs text-muted-foreground">
            {info.collectionName ? `${info.collectionName} · ` : ""}
            {info.completedEpisodes}/{info.targetEpisodes} eps
          </span>
        </div>
      );
    },
    enableSorting: false,
  };
}

function formatDuration(secs: number): string {
  if (secs < 60) return `${Math.floor(secs)}s`;
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m}m ${s}s`;
}

export const stationColumns: ColumnDef<Station, unknown>[] = [
  {
    accessorKey: "name",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Name" />
    ),
    cell: ({ row }) => (
      <span className="font-medium">{row.getValue<string>("name")}</span>
    ),
  },
  {
    accessorKey: "station_type",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Type" />
    ),
    cell: ({ row }) => (
      <Badge variant="chip">
        {typeLabel(row.getValue<string>("station_type"))}
      </Badge>
    ),
  },
  {
    id: "status",
    accessorKey: "status",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Status" />
    ),
    cell: ({ row }) => (
      <StatusDot
        status={row.original.status}
        lastHeartbeat={row.original.last_heartbeat}
      />
    ),
  },
  {
    id: "activity",
    header: "Activity",
    cell: ({ row }) => {
      const { recording_status, upload_queue_depth, status, last_heartbeat } = row.original;
      const resolved = resolveStatus(status, last_heartbeat);
      if (resolved === "offline") return <span className="text-muted-foreground text-sm">-</span>;

      const rec = recording_status;
      if (rec?.is_recording) {
        return (
          <div className="flex flex-col gap-0.5">
            <span className="text-sm text-blue-600 dark:text-blue-400 font-medium">
              Ep {rec.episode_index} &middot; {rec.frame_count} frames
            </span>
            <span className="text-xs text-muted-foreground">
              {formatDuration(rec.duration_secs)}
            </span>
          </div>
        );
      }

      const parts: React.ReactNode[] = [];
      if (rec?.state === "finalizing") {
        parts.push(
          <span key="fin" className="text-xs text-amber-600 dark:text-amber-400">Finalizing ep {rec.episode_index}</span>
        );
      }
      if (upload_queue_depth != null && upload_queue_depth > 0) {
        parts.push(
          <span key="upl" className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <ArrowUpFromLine className="size-3" />
            {upload_queue_depth} pending
          </span>
        );
      }

      if (parts.length === 0) {
        return <span className="text-muted-foreground text-sm">Idle</span>;
      }
      return <div className="flex flex-col gap-0.5">{parts}</div>;
    },
    enableSorting: false,
  },
  {
    id: "operator",
    header: "Operator",
    cell: ({ row }) => {
      const { current_operator, status, last_heartbeat } = row.original;
      const resolved = resolveStatus(status, last_heartbeat);
      if (resolved === "offline") return <span className="text-muted-foreground text-sm">-</span>;
      if (!current_operator) return <span className="text-muted-foreground text-sm">No operator</span>;
      return (
        <span className="inline-flex items-center gap-1 text-sm">
          <User className="size-3 text-muted-foreground" />
          {current_operator.name}
        </span>
      );
    },
    enableSorting: false,
  },
  {
    id: "hardware",
    header: "Hardware",
    cell: ({ row }) => {
      const { connected_hardware, status, last_heartbeat } = row.original;
      const resolved = resolveStatus(status, last_heartbeat);
      if (resolved === "offline") return <span className="text-muted-foreground text-sm">-</span>;
      if (!connected_hardware) return <span className="text-muted-foreground text-sm">-</span>;

      const can = connected_hardware.can_interfaces ?? [];
      const cams = connected_hardware.cameras ?? [];
      const canUp = can.filter((i) => i.state === "up").length;
      const camsAssigned = cams.filter((c) => c.assigned_role != null).length;

      return (
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-0.5">
            <Cable className="size-3" />
            {canUp}/{can.length} CAN
          </span>
          <span>{camsAssigned}/{cams.length} cam</span>
        </div>
      );
    },
    enableSorting: false,
  },
  {
    id: "gpu",
    header: "GPU",
    cell: ({ row }) => {
      const { gpu_live_stats, gpu_info, status, last_heartbeat } = row.original;
      const resolved = resolveStatus(status, last_heartbeat);
      if (resolved === "offline") return <span className="text-muted-foreground text-sm">-</span>;

      if (!gpu_live_stats) {
        if (gpu_info && (gpu_info as Record<string, unknown>).available) {
          return <span className="text-xs text-muted-foreground">{(gpu_info as Record<string, unknown>).name as string}</span>;
        }
        return <span className="text-muted-foreground text-sm">-</span>;
      }

      const util = gpu_live_stats.gpu_utilization_pct;
      const temp = gpu_live_stats.temperature_c;
      const vramUsed = gpu_live_stats.vram_used_mb;
      const vramTotal = gpu_info ? (gpu_info as Record<string, unknown>).vram_total_mb as number : null;

      return (
        <div className="flex flex-col gap-0.5">
          <span className="text-sm tabular-nums">
            {util != null ? `${Math.round(util)}%` : "-"}
            {temp != null && <span className="text-muted-foreground ml-1">{Math.round(temp)}°C</span>}
          </span>
          {vramUsed != null && vramTotal != null && (
            <span className="text-xs text-muted-foreground tabular-nums">
              {(vramUsed / 1024).toFixed(1)}/{(vramTotal / 1024).toFixed(1)} GB
            </span>
          )}
        </div>
      );
    },
    enableSorting: false,
  },
  {
    id: "heartbeat",
    accessorKey: "last_heartbeat",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Last Seen" />
    ),
    cell: ({ row }) => (
      <TimeAgo date={row.original.last_heartbeat} className="text-muted-foreground text-sm" />
    ),
  },
  {
    id: "approval",
    accessorKey: "approval_status",
    header: "Approval",
    cell: ({ row }) => {
      const approval = row.original.approval_status;
      if (approval === "approved") return null;
      return (
        <Badge
          variant="inline"
          className={
            approval === "pending"
              ? "bg-amber-500/15 text-amber-600"
              : "bg-red-500/15 text-red-600"
          }
        >
          {approval === "pending" ? "Pending" : "Rejected"}
        </Badge>
      );
    },
    enableSorting: false,
  },
];
