// Archived tasks page — browse and restore archived tasks.

import { useMemo } from "react";
import { useNavigate, Link } from "react-router-dom";
import { ArrowLeft, ArchiveRestore } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { TimeAgo } from "@/components/ui/time-ago";
import { useArchivedTasks, useRestoreTask } from "@/lib/api/tasks";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import type { Task } from "@/lib/types";

const TASK_TYPE_LABELS: Record<string, string> = {
  data_collection: "Data Collection",
  model_eval: "Model Eval",
  dagger: "DAgger",
  qc_review: "QC Review",
};

export function ArchivedTasksPage() {
  const { data: allTasks, isLoading } = useArchivedTasks();
  const restoreTask = useRestoreTask();
  const navigate = useNavigate();

  useBreadcrumb([
    { label: "Tasks", href: "/tasks" },
    { label: "Archived" },
  ]);

  const archivedTasks = useMemo(
    () => (allTasks ?? []).filter((t) => t.is_archived),
    [allTasks],
  );

  const handleRestore = (task: Task) => {
    restoreTask.mutate(task.id, {
      onSuccess: () => toast.success(`Restored "${task.name}"`),
      onError: (err) => toast.error(err.message),
    });
  };

  if (isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-64" />
        <div className="space-y-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-20" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Button variant="ghost" size="sm" onClick={() => navigate("/tasks")}>
          <ArrowLeft className="size-4" />
          Back
        </Button>
        <div>
          <h1 className="text-2xl font-serif font-bold">Archived Tasks</h1>
          <p className="text-muted-foreground mt-1">
            {archivedTasks.length} archived task{archivedTasks.length !== 1 ? "s" : ""}
          </p>
        </div>
      </div>

      {archivedTasks.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 text-muted-foreground">
          <p className="text-sm">No archived tasks.</p>
        </div>
      ) : (
        <div className="space-y-3">
          {archivedTasks.map((task) => (
            <Card key={task.id}>
              <CardContent className="pt-0">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <Link
                          to={`/tasks/${task.id}`}
                          className="font-medium hover:underline truncate"
                        >
                          {task.name}
                        </Link>
                        <Badge variant="chip">
                          {TASK_TYPE_LABELS[task.task_type] ?? task.task_type}
                        </Badge>
                      </div>
                      {task.description && (
                        <p className="text-sm text-muted-foreground line-clamp-1 mt-0.5">
                          {task.description}
                        </p>
                      )}
                      <p className="text-xs text-muted-foreground mt-1">
                        Created <TimeAgo date={task.created_at} />
                      </p>
                    </div>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => handleRestore(task)}
                    disabled={restoreTask.isPending}
                  >
                    <ArchiveRestore className="size-3.5" />
                    Restore
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
