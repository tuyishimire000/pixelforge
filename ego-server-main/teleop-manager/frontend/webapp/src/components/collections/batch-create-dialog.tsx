import { useState, useMemo } from "react";
import { useBatchCreateCollections, useTasks, useUsers } from "@/lib/api/collections";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox } from "@/components/ui/checkbox";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";
import { Loader2, Search, X } from "lucide-react";
import { toast } from "sonner";

interface BatchCreateDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  defaultTaskId?: string;
}

export function BatchCreateDialog({
  open,
  onOpenChange,
  defaultTaskId,
}: BatchCreateDialogProps) {
  const batchCreate = useBatchCreateCollections();
  const { data: tasks } = useTasks();
  const { data: users } = useUsers();

  const [taskId, setTaskId] = useState(defaultTaskId ?? "");
  const [targetEpisodes, setTargetEpisodes] = useState("");
  const [priority, setPriority] = useState("0");
  const [dueDate, setDueDate] = useState("");
  const [selectedOperatorIds, setSelectedOperatorIds] = useState<Set<string>>(
    new Set(),
  );
  const [operatorQuery, setOperatorQuery] = useState("");

  const operators = useMemo(
    () => users?.filter((u) => (u.role === "operator" || u.role === "manager") && u.is_active) ?? [],
    [users],
  );

  const filteredOperators = useMemo(() => {
    if (!operatorQuery.trim()) return operators;
    const q = operatorQuery.toLowerCase();
    return operators.filter(
      (o) =>
        o.display_name.toLowerCase().includes(q) ||
        o.email.toLowerCase().includes(q),
    );
  }, [operators, operatorQuery]);

  const selectedTask = useMemo(
    () => tasks?.find((t) => t.id === taskId),
    [tasks, taskId],
  );

  const isEvalTask = selectedTask?.task_type === "model_eval";

  const resetForm = () => {
    setTaskId(defaultTaskId ?? "");
    setTargetEpisodes("");
    setPriority("0");
    setDueDate("");
    setSelectedOperatorIds(new Set());
  };

  const toggleOperator = (id: string) => {
    setSelectedOperatorIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const selectAll = () => {
    setSelectedOperatorIds(new Set(operators.map((o) => o.id)));
  };

  const selectNone = () => {
    setSelectedOperatorIds(new Set());
    setOperatorQuery("");
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();

    if (!taskId) {
      toast.error("Please select a task.");
      return;
    }

    const target = parseInt(targetEpisodes, 10);
    if (!target || target <= 0) {
      toast.error(`Target ${isEvalTask ? "trials" : "episodes"} must be a positive number.`);
      return;
    }

    if (selectedOperatorIds.size === 0) {
      toast.error("Select at least one person.");
      return;
    }

    batchCreate.mutate(
      {
        task_id: taskId,
        target_episodes: isEvalTask ? 0 : target,
        target_trials: isEvalTask ? target : undefined,
        operator_ids: Array.from(selectedOperatorIds),
        priority: parseInt(priority, 10) || 0,
        due_date: dueDate || undefined,
      },
      {
        onSuccess: (data) => {
          toast.success(
            `Created ${data.length} collection${data.length === 1 ? "" : "s"}`,
          );
          resetForm();
          onOpenChange(false);
        },
        onError: (err) => {
          toast.error(`Failed to create collections: ${err.message}`);
        },
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg max-h-[85vh]">
        <DialogHeader>
          <DialogTitle>Batch Create Collections</DialogTitle>
          <DialogDescription>
            Create one collection per person for the same task. Each person
            gets their own collection, auto-assigned.
          </DialogDescription>
        </DialogHeader>

        <form
          onSubmit={handleSubmit}
          className="flex flex-col gap-4 min-h-0 flex-1"
        >
          {/* Task */}
          {!defaultTaskId && (
            <div className="space-y-2">
              <Label htmlFor="batch-task">Task</Label>
              <Select value={taskId} onValueChange={setTaskId}>
                <SelectTrigger>
                  <SelectValue placeholder="Select a task" />
                </SelectTrigger>
                <SelectContent>
                  {(tasks ?? []).map((t) => (
                    <SelectItem key={t.id} value={t.id}>
                      {t.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}

          {/* Target Episodes + Priority + Due Date */}
          <div className="grid grid-cols-3 gap-3">
            <div className="space-y-2">
              <Label htmlFor="batch-target">{isEvalTask ? "Trials" : "Episodes"}</Label>
              <Input
                id="batch-target"
                type="number"
                min={1}
                value={targetEpisodes}
                onChange={(e) => setTargetEpisodes(e.target.value)}
                placeholder={isEvalTask ? "20" : "50"}
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="batch-priority">Priority</Label>
              <Select value={priority} onValueChange={setPriority}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="0">No priority</SelectItem>
                  <SelectItem value="1">Low</SelectItem>
                  <SelectItem value="2">Medium</SelectItem>
                  <SelectItem value="3">High</SelectItem>
                  <SelectItem value="4">Urgent</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="batch-due">Due Date</Label>
              <Input
                id="batch-due"
                type="date"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
              />
            </div>
          </div>

          <Separator />

          {/* Operator Selection */}
          <div className="space-y-2 min-h-0 flex flex-col">
            <div className="flex items-center justify-between">
              <Label>
                People{" "}
                <span className="text-muted-foreground font-normal">
                  ({selectedOperatorIds.size} selected)
                </span>
              </Label>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-6 text-xs"
                  onClick={selectAll}
                >
                  All
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-6 text-xs"
                  onClick={selectNone}
                >
                  None
                </Button>
              </div>
            </div>

            <div className="rounded-md border border-border">
              {/* Search */}
              <div className="flex items-center gap-2 px-2.5 py-2 border-b border-border">
                <Search className="size-3.5 text-muted-foreground shrink-0" />
                <input
                  value={operatorQuery}
                  onChange={(e) => setOperatorQuery(e.target.value)}
                  placeholder="Search people..."
                  className="flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
                />
                {operatorQuery && (
                  <button
                    type="button"
                    onClick={() => setOperatorQuery("")}
                    className="text-muted-foreground hover:text-foreground"
                  >
                    <X className="size-3" />
                  </button>
                )}
              </div>

              <div className="overflow-y-auto max-h-[200px] p-2 space-y-1">
              {filteredOperators.length === 0 ? (
                <p className="text-sm text-muted-foreground py-4 text-center">
                  {operatorQuery ? "No matching people" : "No active people found."}
                </p>
              ) : (
                filteredOperators.map((op) => (
                  <label
                    key={op.id}
                    className={cn(
                      "flex items-center gap-3 px-2 py-1.5 rounded-md cursor-pointer transition-colors",
                      selectedOperatorIds.has(op.id)
                        ? "bg-highlight-soft"
                        : "hover:bg-hover",
                    )}
                  >
                    <Checkbox
                      checked={selectedOperatorIds.has(op.id)}
                      onCheckedChange={() => toggleOperator(op.id)}
                    />
                    <div className="min-w-0 flex-1">
                      <span className="text-sm font-medium">
                        {op.display_name}
                      </span>
                      <span className="text-xs text-muted-foreground ml-2">
                        {op.email}
                      </span>
                    </div>
                  </label>
                ))
              )}
              </div>
            </div>

            {/* Selected badges */}
            {selectedOperatorIds.size > 0 && (
              <div className="flex flex-wrap gap-1">
                {Array.from(selectedOperatorIds).map((id) => {
                  const op = operators.find((o) => o.id === id);
                  return (
                    <Badge
                      key={id}
                      variant="chip"
                      className="bg-highlight-soft text-highlight cursor-pointer"
                      onClick={() => toggleOperator(id)}
                    >
                      {op?.display_name ?? id.slice(0, 8)} x
                    </Badge>
                  );
                })}
              </div>
            )}
          </div>

          {/* Preview */}
          {selectedOperatorIds.size > 0 && selectedTask && (
            <p className="text-xs text-muted-foreground">
              Will create{" "}
              <span className="font-medium text-foreground">
                {selectedOperatorIds.size}
              </span>{" "}
              collection{selectedOperatorIds.size === 1 ? "" : "s"} for{" "}
              <span className="font-medium text-foreground">
                {selectedTask.name}
              </span>
              , each with {targetEpisodes || "?"} target {isEvalTask ? "trials" : "episodes"}.
            </p>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="highlight"
              disabled={batchCreate.isPending}
            >
              {batchCreate.isPending ? (
                <>
                  <Loader2 className="size-4 animate-spin" />
                  Creating...
                </>
              ) : selectedOperatorIds.size > 0 ? (
                `Create ${selectedOperatorIds.size} Collection${selectedOperatorIds.size === 1 ? "" : "s"}`
              ) : (
                "Create Collections"
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
