// Column definitions for the Tasks DataTable.

import type { ColumnDef } from "@tanstack/react-table";
import type { Task, Collection } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import {
  ROBOT_TYPE_LABELS,
  ARM_PLATFORM_LABELS,
  type RobotType,
  type ArmPlatform,
} from "@/lib/robot-config";
import { TimeAgo } from "@/components/ui/time-ago";

const TASK_TYPE_LABELS: Record<string, string> = {
  data_collection: "Data Collection",
  model_eval: "Model Eval",
  dagger: "DAgger",
  qc_review: "QC Review",
};

export interface TaskAggregates {
  collections: number;
  assignedCollections: number;
  inProgressCollections: number;
  completedCollections: number;
  completedEpisodes: number;
  targetEpisodes: number;
}

export function createTaskColumns(
  aggregatesMap: Map<string, TaskAggregates>,
): ColumnDef<Task, unknown>[] {
  return [
    {
      accessorKey: "name",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Name" />
      ),
      cell: ({ row }) => (
        <span className="font-medium">{row.getValue("name")}</span>
      ),
    },
    {
      accessorKey: "task_type",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Type" />
      ),
      cell: ({ row }) => {
        const type = row.getValue("task_type") as string;
        return (
          <Badge variant="chip">{TASK_TYPE_LABELS[type] ?? type}</Badge>
        );
      },
    },
    {
      id: "config",
      header: "Config",
      cell: ({ row }) => {
        const config = row.original.robot_config;
        if (!config || !(config as Record<string, unknown>).schema_version) {
          return <span className="text-muted-foreground">—</span>;
        }
        const rc = config as unknown as { robot_type?: string; arm_platform?: string | null; cameras?: unknown[]; custom_arm_name?: string | null };
        return (
          <div className="flex items-center gap-1 flex-wrap">
            <Badge variant="inline">
              {ROBOT_TYPE_LABELS[rc.robot_type as RobotType] ?? rc.robot_type}
            </Badge>
            {rc.arm_platform && (
              <Badge variant="inline">
                {ARM_PLATFORM_LABELS[rc.arm_platform as ArmPlatform] ?? rc.custom_arm_name ?? rc.arm_platform}
              </Badge>
            )}
            {rc.cameras && (
              <span className="text-[10px] text-muted-foreground">
                {rc.cameras.length} cam
              </span>
            )}
          </div>
        );
      },
    },
    {
      id: "collections",
      header: "Collections",
      cell: ({ row }) => {
        const agg = aggregatesMap.get(row.original.id);
        if (!agg || agg.collections === 0) {
          return <span className="text-muted-foreground">-</span>;
        }
        const parts: { label: string; highlight?: boolean }[] = [];
        if (agg.inProgressCollections > 0)
          parts.push({ label: `${agg.inProgressCollections} in progress`, highlight: true });
        if (agg.assignedCollections > 0)
          parts.push({ label: `${agg.assignedCollections} assigned` });
        if (agg.completedCollections > 0)
          parts.push({ label: `${agg.completedCollections} done` });
        const other = agg.collections - agg.inProgressCollections - agg.assignedCollections - agg.completedCollections;
        if (other > 0)
          parts.push({ label: `${other} other` });
        return (
          <span className="tabular-nums text-sm">
            {parts.map((p, i) => (
              <span key={i}>
                {i > 0 && <span className="text-muted-foreground"> · </span>}
                <span className={p.highlight ? "text-highlight" : "text-muted-foreground"}>
                  {p.label}
                </span>
              </span>
            ))}
          </span>
        );
      },
      sortingFn: (a, b) => {
        const aCount = aggregatesMap.get(a.original.id)?.collections ?? 0;
        const bCount = aggregatesMap.get(b.original.id)?.collections ?? 0;
        return aCount - bCount;
      },
    },
    {
      id: "progress",
      header: "Progress",
      cell: ({ row }) => {
        const agg = aggregatesMap.get(row.original.id);
        if (!agg || agg.targetEpisodes === 0) {
          return <span className="text-muted-foreground">-</span>;
        }
        const pct = Math.round(
          (agg.completedEpisodes / agg.targetEpisodes) * 100,
        );
        return (
          <div className="flex items-center gap-2 min-w-[140px]">
            <div className="flex-1 h-1.5 rounded-full bg-surface overflow-hidden">
              <div
                className="h-full rounded-full bg-highlight transition-all"
                style={{ width: `${pct}%` }}
              />
            </div>
            <span className="text-xs tabular-nums text-muted-foreground whitespace-nowrap">
              {agg.completedEpisodes}/{agg.targetEpisodes}
            </span>
          </div>
        );
      },
      sortingFn: (a, b) => {
        const aggA = aggregatesMap.get(a.original.id);
        const aggB = aggregatesMap.get(b.original.id);
        const pctA =
          aggA && aggA.targetEpisodes > 0
            ? aggA.completedEpisodes / aggA.targetEpisodes
            : 0;
        const pctB =
          aggB && aggB.targetEpisodes > 0
            ? aggB.completedEpisodes / aggB.targetEpisodes
            : 0;
        return pctA - pctB;
      },
    },
    {
      accessorKey: "created_at",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Created" />
      ),
      cell: ({ row }) => (
        <TimeAgo date={row.getValue("created_at")} className="text-muted-foreground text-sm" />
      ),
    },
  ];
}

/** Build per-task aggregates from the full collections list. */
export function buildTaskAggregates(
  collections: Collection[],
): Map<string, TaskAggregates> {
  const map = new Map<string, TaskAggregates>();
  for (const c of collections) {
    let agg = map.get(c.task_id);
    if (!agg) {
      agg = { collections: 0, assignedCollections: 0, inProgressCollections: 0, completedCollections: 0, completedEpisodes: 0, targetEpisodes: 0 };
      map.set(c.task_id, agg);
    }
    agg.collections += 1;
    if (c.status === "in_progress") {
      agg.inProgressCollections += 1;
    } else if (c.status === "assigned") {
      agg.assignedCollections += 1;
    } else if (c.status === "completed") {
      agg.completedCollections += 1;
    }
    agg.completedEpisodes += c.completed_episodes;
    agg.targetEpisodes += c.target_episodes;
  }
  return map;
}

// Backward-compatible static export (no aggregates)
export const taskColumns: ColumnDef<Task, unknown>[] = createTaskColumns(new Map());
