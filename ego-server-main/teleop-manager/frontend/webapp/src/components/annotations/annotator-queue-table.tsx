// Annotator queue table: episodes grouped by task with per-task progress bars.

import { useState } from "react";
import { ChevronDown, ChevronRight, AlertTriangle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type {
  AnnotatorQueueGroup,
  AnnotatorQueueItem,
  AnnotationAssignmentStatus,
} from "@/lib/types";

interface AnnotatorQueueTableProps {
  groups: AnnotatorQueueGroup[];
  isLoading: boolean;
  onEpisodeClick: (assignment: AnnotatorQueueItem) => void;
}

const STATUS_STYLE: Record<
  AnnotationAssignmentStatus,
  string
> = {
  assigned: "bg-muted text-muted-foreground",
  in_progress: "bg-info-soft text-info",
  submitted: "bg-warning-soft text-warning",
  verified: "bg-success-soft text-success",
  rejected: "bg-destructive-soft text-destructive",
};

function StatusBadge({ status }: { status: AnnotationAssignmentStatus }) {
  return (
    <span
      className={cn(
        "text-[11px] font-medium px-2 py-0.5 rounded-full inline-flex items-center",
        STATUS_STYLE[status] ?? "bg-muted text-muted-foreground",
      )}
    >
      {status.replace("_", " ")}
    </span>
  );
}

function TaskGroup({
  group,
  onEpisodeClick,
}: {
  group: AnnotatorQueueGroup;
  onEpisodeClick: (assignment: AnnotatorQueueItem) => void;
}) {
  const [expanded, setExpanded] = useState(true);
  const progressPct = group.total > 0 ? Math.round((group.done / group.total) * 100) : 0;

  return (
    <div className="mb-3">
      {/* Group header */}
      <button
        onClick={() => setExpanded((p) => !p)}
        className="w-full bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-lg p-3 mb-1 flex items-center gap-3 text-left hover:bg-card/70 transition-colors"
      >
        {expanded ? (
          <ChevronDown className="size-4 shrink-0 text-muted-foreground" />
        ) : (
          <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
        )}

        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[14px] font-semibold truncate">
              {group.task_name}
            </span>
            <span className="text-[12px] text-muted-foreground font-mono shrink-0">
              {group.done}/{group.total} done
            </span>
          </div>

          {/* Progress bar */}
          <div className="mt-1.5 h-1 w-full rounded-full bg-muted overflow-hidden">
            <div
              className="h-full rounded-full bg-highlight transition-all"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      </button>

      {/* Table rows */}
      {expanded && (
        <div className="ml-2">
          {group.items.map((item) => (
            <button
              key={item.id}
              onClick={() => onEpisodeClick(item)}
              className="w-full flex items-center gap-4 px-3 py-2 text-left text-[14px] border-b border-border/50 last:border-0 hover:bg-highlight-soft/50 transition-colors rounded-md"
            >
              <span className="font-mono text-[13px] w-16 shrink-0">
                #{item.episode_index}
              </span>

              <StatusBadge status={item.status} />

              <span className="text-[12px] text-muted-foreground flex-1 truncate">
                {item.collection_name ?? ""}
              </span>

              <span className="text-[12px] text-muted-foreground shrink-0">
                {item.assigned_at
                  ? new Date(item.assigned_at).toLocaleDateString()
                  : ""}
              </span>

              {item.status === "rejected" && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <AlertTriangle className="size-4 text-destructive shrink-0" />
                  </TooltipTrigger>
                  <TooltipContent side="left" className="max-w-[240px]">
                    <p className="text-[12px]">
                      {item.rejection_notes ?? "Rejected by reviewer"}
                    </p>
                  </TooltipContent>
                </Tooltip>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function AnnotatorQueueTable({
  groups,
  isLoading,
  onEpisodeClick,
}: AnnotatorQueueTableProps) {
  if (isLoading) {
    return (
      <div className="space-y-3">
        {[1, 2].map((i) => (
          <Skeleton key={i} className="h-24 w-full rounded-lg" />
        ))}
      </div>
    );
  }

  if (groups.length === 0) {
    return (
      <div className="bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-8 text-center">
        <p className="text-muted-foreground text-[14px]">
          No assignments yet. Your manager will assign episodes to you.
        </p>
      </div>
    );
  }

  return (
    <div>
      {groups.map((group) => (
        <TaskGroup
          key={group.task_id}
          group={group}
          onEpisodeClick={onEpisodeClick}
        />
      ))}
    </div>
  );
}
