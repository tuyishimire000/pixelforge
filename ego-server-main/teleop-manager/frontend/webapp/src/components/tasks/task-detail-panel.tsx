// Task detail slide-over panel shown when clicking a task row.

import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { useTask } from "@/lib/api/tasks";
import { RobotConfigDisplay } from "@/components/tasks/robot-config-display";
import type { Task } from "@/lib/types";

const TASK_TYPE_LABELS: Record<string, string> = {
  data_collection: "Data Collection",
  model_eval: "Model Eval",
  dagger: "DAgger",
  qc_review: "QC Review",
};

interface TaskDetailPanelProps {
  taskId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

function DetailSection({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <h3 className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
        {label}
      </h3>
      <div>{children}</div>
    </div>
  );
}

function TaskDetailContent({ task }: { task: Task }) {
  return (
    <div className="space-y-5">
      {/* Type */}
      <DetailSection label="Type">
        <Badge variant="chip">
          {TASK_TYPE_LABELS[task.task_type] ?? task.task_type}
        </Badge>
      </DetailSection>

      {/* Description */}
      {task.description && (
        <DetailSection label="Description">
          <p className="text-sm text-foreground leading-relaxed">
            {task.description}
          </p>
        </DetailSection>
      )}

      {/* Objects */}
      {task.objects_list && task.objects_list.length > 0 && (
        <DetailSection label="Objects">
          <ul className="space-y-1">
            {task.objects_list.map((obj, i) => (
              <li
                key={i}
                className="text-sm text-foreground flex items-center gap-2"
              >
                <span className="size-1.5 rounded-full bg-muted-foreground/40" />
                {obj}
              </li>
            ))}
          </ul>
        </DetailSection>
      )}

      {/* Expected Steps */}
      {task.expected_action_sequence && task.expected_action_sequence.length > 0 && (
        <DetailSection label="Expected Steps">
          <ol className="space-y-1 list-decimal list-inside">
            {task.expected_action_sequence.map((step, i) => (
              <li key={i} className="text-sm text-foreground">{step}</li>
            ))}
          </ol>
        </DetailSection>
      )}

      {/* Setup Notes */}
      {task.setup_notes && (
        <DetailSection label="Setup Notes">
          <p className="text-sm text-foreground whitespace-pre-wrap leading-relaxed">
            {task.setup_notes}
          </p>
        </DetailSection>
      )}

      {/* Robot Config */}
      {task.robot_config && (
        <DetailSection label="Robot Config">
          <RobotConfigDisplay config={task.robot_config} />
        </DetailSection>
      )}

      {/* Created */}
      {task.created_at && (
        <DetailSection label="Created">
          <p className="text-sm text-muted-foreground">
            {new Date(task.created_at).toLocaleString()}
          </p>
        </DetailSection>
      )}
    </div>
  );
}

function TaskDetailSkeleton() {
  return (
    <div className="space-y-5">
      <div className="space-y-1.5">
        <Skeleton className="h-3 w-12" />
        <Skeleton className="h-6 w-24" />
      </div>
      <div className="space-y-1.5">
        <Skeleton className="h-3 w-16" />
        <Skeleton className="h-16 w-full" />
      </div>
      <div className="space-y-1.5">
        <Skeleton className="h-3 w-12" />
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-4 w-28" />
      </div>
    </div>
  );
}

export function TaskDetailPanel({
  taskId,
  open,
  onOpenChange,
}: TaskDetailPanelProps) {
  const { data: task, isLoading } = useTask(taskId);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-[540px] sm:max-w-[540px] p-0 flex flex-col"
      >
        <SheetHeader className="px-6 pt-6 pb-4 border-b border-border">
          <SheetTitle className="text-lg font-serif">
            {isLoading ? (
              <Skeleton className="h-6 w-48" />
            ) : (
              task?.name ?? "Task"
            )}
          </SheetTitle>
          <SheetDescription className="sr-only">
            Task detail panel
          </SheetDescription>
        </SheetHeader>

        <ScrollArea className="flex-1 px-6 py-5">
          {isLoading ? (
            <TaskDetailSkeleton />
          ) : task ? (
            <TaskDetailContent task={task} />
          ) : (
            <p className="text-muted-foreground text-sm">Task not found.</p>
          )}
        </ScrollArea>
      </SheetContent>
    </Sheet>
  );
}
