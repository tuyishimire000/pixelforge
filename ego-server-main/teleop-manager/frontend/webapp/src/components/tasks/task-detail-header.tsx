// Task detail page header with inline name editing, archive/restore, and duplicate.

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  ArchiveRestore,
  ArrowLeft,
  Copy,
  Pencil,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useUpdateTask, useArchiveTask, useRestoreTask } from "@/lib/api/tasks";
import { TASK_TYPE_LABELS } from "@/lib/format";
import { cn } from "@/lib/utils";
import { DatasetHeaderButton } from "@/components/tasks/dataset-section";
import type { Task } from "@/lib/types";

export function TaskDetailHeader({ task, onDuplicate }: { task: Task; onDuplicate: () => void }) {
  const navigate = useNavigate();
  const updateTask = useUpdateTask();
  const archiveTask = useArchiveTask();
  const restoreTask = useRestoreTask();

  const [editingName, setEditingName] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [confirmArchive, setConfirmArchive] = useState(false);

  const isReadOnly = task.is_archived;
  const isQcTask = task.task_type === "qc_review";

  return (
    <div className="flex items-center gap-3">
      <Button variant="ghost" size="sm" onClick={() => navigate("/tasks")}>
        <ArrowLeft className="size-4" />
        Back
      </Button>
      <div className="flex items-center gap-2 flex-1">
        {editingName && !isReadOnly ? (
          <div className="flex items-center gap-2">
            <Input
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  updateTask.mutate(
                    { id: task.id, payload: { name: draftName } },
                    {
                      onSuccess: () => {
                        setEditingName(false);
                        toast.success("Name updated");
                      },
                      onError: (err) => toast.error(err.message),
                    },
                  );
                }
                if (e.key === "Escape") setEditingName(false);
              }}
              autoFocus
              className="text-2xl font-serif font-bold h-auto py-0 px-1"
            />
            <Button size="sm" variant="ghost" onClick={() => setEditingName(false)}>
              <X className="size-3.5" />
            </Button>
          </div>
        ) : (
          <h1
            className={cn(
              "text-2xl font-serif font-bold flex items-center gap-1.5",
              !isReadOnly && "cursor-pointer hover:text-foreground/80 transition-colors group",
            )}
            onClick={() => {
              if (isReadOnly) return;
              setEditingName(true);
              setDraftName(task.name);
            }}
          >
            {task.name}
            {!isReadOnly && (
              <Pencil className="size-3 opacity-0 group-hover:opacity-50 transition-opacity" />
            )}
          </h1>
        )}
        <Badge variant="chip">
          {TASK_TYPE_LABELS[task.task_type] ?? task.task_type}
        </Badge>
        {isReadOnly && (
          <Badge variant="chip" className="bg-amber-500/10 text-amber-600 border-amber-500/20">
            Archived
          </Badge>
        )}
      </div>
      <div className="ml-auto flex items-center gap-1">
        {!isQcTask && !isReadOnly && (
          <DatasetHeaderButton taskId={task.id} />
        )}
        {isQcTask && !isReadOnly && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate(`/qc/task/${task.id}`)}
          >
            <ShieldCheck className="size-3.5" />
            Open QC Queue
          </Button>
        )}
        {!isReadOnly && (
          <Button
            variant="ghost"
            size="sm"
            onClick={onDuplicate}
          >
            <Copy className="size-3.5" />
            Duplicate
          </Button>
        )}
        {isReadOnly ? (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              restoreTask.mutate(task.id, {
                onSuccess: () => toast.success("Task restored"),
                onError: (err) => toast.error(err.message),
              });
            }}
            disabled={restoreTask.isPending}
          >
            <ArchiveRestore className="size-3.5" />
            Restore
          </Button>
        ) : !confirmArchive ? (
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground hover:text-destructive"
            onClick={() => setConfirmArchive(true)}
          >
            <Trash2 className="size-3.5" />
            Archive
          </Button>
        ) : (
          <div className="flex items-center gap-2">
            <span className="text-xs text-destructive">Archive this task?</span>
            <Button
              variant="destructive"
              size="sm"
              onClick={() => {
                archiveTask.mutate(task.id, {
                  onSuccess: () => navigate("/tasks"),
                });
              }}
              disabled={archiveTask.isPending}
            >
              Confirm
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setConfirmArchive(false)}
            >
              Cancel
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
