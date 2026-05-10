// QC task details card with inline-editable description.

import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Pencil } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useUpdateTask, useTasks } from "@/lib/api/tasks";
import { DetailSection } from "@/components/tasks/detail-section";
import { cn } from "@/lib/utils";
import type { Task } from "@/lib/types";

export function QcDetailsCard({ task }: { task: Task }) {
  const updateTask = useUpdateTask();
  const { data: allTasks } = useTasks();
  const [editingDescription, setEditingDescription] = useState(false);
  const [draftValue, setDraftValue] = useState("");

  const isReadOnly = task.is_archived;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {(task.description || editingDescription) && (
          <DetailSection label="Description">
            {editingDescription ? (
              <div className="space-y-2">
                <Textarea
                  value={draftValue}
                  onChange={(e) => setDraftValue(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") setEditingDescription(false);
                  }}
                  autoFocus
                  className="text-sm"
                  rows={4}
                />
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="highlight"
                    disabled={updateTask.isPending}
                    onClick={() => {
                      updateTask.mutate(
                        { id: task.id, payload: { description: draftValue || null } },
                        {
                          onSuccess: () => {
                            setEditingDescription(false);
                            toast.success("Description updated");
                          },
                          onError: (err) => toast.error(err.message),
                        },
                      );
                    }}
                  >
                    Save
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setEditingDescription(false)}>
                    Cancel
                  </Button>
                </div>
              </div>
            ) : (
              <p
                className={cn(
                  "text-sm text-foreground leading-relaxed flex items-start gap-1.5",
                  !isReadOnly && "cursor-pointer hover:text-foreground/80 transition-colors group",
                )}
                onClick={() => {
                  if (isReadOnly) return;
                  setEditingDescription(true);
                  setDraftValue(task.description ?? "");
                }}
              >
                <span>{task.description}</span>
                {!isReadOnly && (
                  <Pencil className="size-3 mt-0.5 shrink-0 opacity-0 group-hover:opacity-50 transition-opacity" />
                )}
              </p>
            )}
          </DetailSection>
        )}

        <DetailSection label="QC Configuration">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">Filter:</span>
              <Badge variant="chip">
                {task.qc_config?.qc_filter ?? "unreviewed"}
              </Badge>
            </div>
            {task.qc_config?.source_task_ids && task.qc_config.source_task_ids.length > 0 && (
              <div className="space-y-1">
                <span className="text-sm text-muted-foreground">Source tasks:</span>
                <div className="flex flex-wrap gap-1.5">
                  {task.qc_config.source_task_ids.map((stId) => {
                    const t = (allTasks ?? []).find((t) => t.id === stId);
                    return (
                      <Link key={stId} to={`/tasks/${stId}`}>
                        <Badge variant="inline" className="cursor-pointer hover:bg-muted">
                          {t?.name ?? stId.slice(0, 8)}
                        </Badge>
                      </Link>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </DetailSection>
      </CardContent>
    </Card>
  );
}
