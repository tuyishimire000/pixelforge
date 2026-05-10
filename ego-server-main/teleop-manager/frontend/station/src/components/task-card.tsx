/**
 * Task row — compact list item for the task sidebar.
 *
 * Two-line row: top line has priority icon, task name, progress fraction,
 * and hardware compatibility indicator. Bottom line shows robot type
 * (single arm / bimanual), task type, and object count metadata.
 */

import { useTaskStore } from "@/stores/taskStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import { checkTaskCompat } from "@/lib/hardware-compat";
import { PriorityBadge } from "@/components/priority-badge";
import { cn } from "@/lib/utils";
import { CheckCircle, AlertTriangle, XCircle } from "lucide-react";
import type { CollectionResponse, TaskResponse } from "@/lib/tauri";

// ---------------------------------------------------------------------------
// robot_config shape (subset for display)
// ---------------------------------------------------------------------------

interface RobotConfig {
  robot_type?: "single_arm" | "bimanual";
  arm_platform?: string;
}

// ---------------------------------------------------------------------------
// Compact compat indicator
// ---------------------------------------------------------------------------

function CompatIndicator({ task }: { task: TaskResponse | null }) {
  const profile = useHardwareStore((s) => s.profile);
  if (!task) return null;

  const result = checkTaskCompat(task, profile);
  if (result.status === "compatible") {
    return <CheckCircle className="size-3 text-emerald-500 shrink-0" />;
  }
  if (result.status === "partial") {
    return <AlertTriangle className="size-3 text-amber-500 shrink-0" />;
  }
  return <XCircle className="size-3 text-destructive shrink-0" />;
}

// ---------------------------------------------------------------------------
// Task metadata subtitle
// ---------------------------------------------------------------------------

const taskTypeLabels: Record<string, string> = {
  data_collection: "Collection",
  model_eval: "Eval",
  dagger: "DAgger",
  qc_review: "QC",
};

function TaskMeta({ task }: { task: TaskResponse | null }) {
  if (!task) return null;

  const config = task.robot_config as RobotConfig | undefined;
  const robotType = config?.robot_type;
  const platform = config?.arm_platform;
  const taskType = taskTypeLabels[task.task_type] ?? task.task_type;
  const objectCount = task.objects_list?.length ?? 0;

  const parts: string[] = [];

  // Robot type (key info the user asked for)
  if (robotType === "bimanual") {
    parts.push("Bimanual");
  } else if (robotType === "single_arm") {
    parts.push("Single Arm");
  }

  // Arm platform (e.g. "so100")
  if (platform) {
    parts.push(platform);
  }

  // Task type (unless it's the default "Collection")
  if (task.task_type !== "data_collection") {
    parts.push(taskType);
  }

  // Object count
  if (objectCount > 0) {
    parts.push(`${objectCount} obj`);
  }

  if (parts.length === 0) return null;

  return (
    <span className="truncate text-[10px] text-muted-foreground/70">
      {parts.join(" · ")}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

interface TaskCardProps {
  collection: CollectionResponse;
}

export function TaskCard({ collection }: TaskCardProps) {
  const previewedCollectionId = useTaskStore((s) => s.previewedCollectionId);
  const selectedCollection = useTaskStore((s) => s.selectedCollection);
  const previewCollection = useTaskStore((s) => s.previewCollection);
  const taskDetails = useTaskStore((s) => s.taskDetails);

  const isPreviewed = previewedCollectionId === collection.id;
  const isSelected = selectedCollection?.id === collection.id;
  const task = taskDetails[collection.task_id] ?? null;

  const displayName =
    collection.name ?? collection.dataset_name ?? "Untitled Collection";
  const isEval =
    collection.target_trials != null && collection.target_trials > 0;
  const completed = isEval
    ? (collection.completed_trials ?? 0)
    : collection.completed_episodes;
  const target = isEval
    ? (collection.target_trials ?? 0)
    : collection.target_episodes;
  const isDone = completed >= target && target > 0;

  return (
    <button
      type="button"
      className={cn(
        "flex items-center gap-2 w-full text-left px-3 py-2 transition-colors",
        "hover:bg-accent/50",
        isPreviewed && "bg-accent",
        isSelected && "bg-accent ring-1 ring-primary/50",
      )}
      onClick={() => previewCollection(collection)}
    >
      {/* Priority icon */}
      {collection.priority >= 1 ? (
        <span className="shrink-0 self-start mt-0.5">
          <PriorityBadge priority={collection.priority} showLabel={false} />
        </span>
      ) : (
        <span className="w-3.5 shrink-0" />
      )}

      {/* Name + metadata */}
      <div className="min-w-0 flex-1 flex flex-col">
        <span className="truncate text-[13px] font-medium">
          {displayName}
        </span>
        <TaskMeta task={task} />
      </div>

      {/* Progress */}
      <span
        className={cn(
          "shrink-0 text-[11px] font-mono tabular-nums self-start mt-0.5",
          isDone ? "text-emerald-500" : "text-muted-foreground",
        )}
      >
        {completed}/{target}
      </span>

      {/* Compat */}
      <span className="self-start mt-0.5">
        <CompatIndicator task={task} />
      </span>
    </button>
  );
}
