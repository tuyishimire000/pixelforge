// Task assignment configuration panel.
//
// Split into AssignmentSettingsCard (config toggles) and AnnotatorPoolCard
// (assignee pool management). AssignmentConfigSection wraps both for
// backwards compatibility on the QC-reviewers tab.

import { useState, useMemo } from "react";
import { toast } from "sonner";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { Settings2, UserPlus, X, Users } from "lucide-react";
import { useUsers } from "@/lib/api/users";
import {
  useAssignmentConfig,
  useUpdateAssignmentConfig,
  useTaskAssignees,
  useSetTaskAssignees,
  type AssignmentConfig,
  type Assignee,
} from "@/lib/api/task-assignments";
import type { User } from "@/lib/types";

// ---- Assignment Settings Card ----

interface AssignmentSettingsCardProps {
  taskId: string;
  taskType: string;
}

export function AssignmentSettingsCard({
  taskId,
  taskType,
}: AssignmentSettingsCardProps) {
  const { data: config, isLoading: configLoading } =
    useAssignmentConfig(taskId);
  const updateConfig = useUpdateAssignmentConfig(taskId);

  const handleToggle = (
    field: keyof AssignmentConfig,
    currentValue: boolean,
  ) => {
    updateConfig.mutate(
      { [field]: !currentValue },
      {
        onSuccess: () => toast.success("Config updated"),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  if (configLoading) {
    return <Skeleton className="h-48 rounded-xl" />;
  }

  const isAnnotationTask = taskType !== "qc_review";

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base flex items-center gap-2">
          <Settings2 className="size-4" />
          Assignment Settings
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <label className="flex items-center gap-3 cursor-pointer">
          <Checkbox
            checked={config?.auto_distribute ?? false}
            onCheckedChange={() =>
              handleToggle(
                "auto_distribute",
                config?.auto_distribute ?? false,
              )
            }
          />
          <div>
            <p className="text-[13px] font-medium">Auto-distribute</p>
            <p className="text-[11px] text-muted-foreground">
              {isAnnotationTask
                ? "Automatically assign episodes to annotators when QC is approved"
                : "Automatically distribute QC results when they arrive"}
            </p>
          </div>
        </label>

        {isAnnotationTask && (
          <label className="flex items-center gap-3 cursor-pointer">
            <Checkbox
              checked={config?.auto_pipeline ?? false}
              onCheckedChange={() =>
                handleToggle("auto_pipeline", config?.auto_pipeline ?? false)
              }
            />
            <div>
              <p className="text-[13px] font-medium">
                Auto-run VLM pipeline
              </p>
              <p className="text-[11px] text-muted-foreground">
                Trigger ensemble annotation pipeline when episodes are
                assigned
              </p>
            </div>
          </label>
        )}

        <label className="flex items-center gap-3 cursor-pointer">
          <Checkbox
            checked={config?.self_review_prevention ?? true}
            onCheckedChange={() =>
              handleToggle(
                "self_review_prevention",
                config?.self_review_prevention ?? true,
              )
            }
          />
          <div>
            <p className="text-[13px] font-medium">
              Prevent self-review
            </p>
            <p className="text-[11px] text-muted-foreground">
              Don't assign episodes to the operator who recorded them
            </p>
          </div>
        </label>

        <div className="flex items-center gap-3">
          <div className="w-20">
            <Input
              type="number"
              min={1}
              placeholder="∞"
              value={config?.max_concurrent_per_user ?? ""}
              onChange={(e) => {
                const val = e.target.value
                  ? parseInt(e.target.value, 10)
                  : null;
                updateConfig.mutate(
                  { max_concurrent_per_user: val },
                  {
                    onSuccess: () => toast.success("Config updated"),
                    onError: (err) => toast.error(err.message),
                  },
                );
              }}
            />
          </div>
          <div>
            <p className="text-[13px] font-medium">
              Max concurrent per user
            </p>
            <p className="text-[11px] text-muted-foreground">
              Limit active assignments per person (empty = unlimited)
            </p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

// ---- Annotator Pool Card ----

interface AnnotatorPoolCardProps {
  taskId: string;
  taskType: string;
}

export function AnnotatorPoolCard({
  taskId,
  taskType,
}: AnnotatorPoolCardProps) {
  const { data: config } = useAssignmentConfig(taskId);
  const { data: assigneeData, isLoading: assigneesLoading } =
    useTaskAssignees(taskId);
  const setAssignees = useSetTaskAssignees(taskId);
  const { data: allUsers } = useUsers();

  const [addingAssignees, setAddingAssignees] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const assignees = assigneeData?.assignees ?? [];
  const existingIds = new Set(assignees.map((a) => a.id));

  const eligibleRoles = config?.eligible_roles ?? ["operator", "annotator"];
  const availableUsers = useMemo(
    () =>
      (allUsers ?? []).filter(
        (u: User) =>
          u.is_active &&
          !existingIds.has(u.id) &&
          eligibleRoles.includes(u.role),
      ),
    [allUsers, existingIds, eligibleRoles],
  );

  const poolLabel = taskType === "qc_review" ? "Reviewers" : "Annotators";

  const toggleUser = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleAddAssignees = () => {
    const allIds = [...Array.from(existingIds), ...Array.from(selectedIds)];
    setAssignees.mutate(allIds, {
      onSuccess: () => {
        toast.success(`Added ${selectedIds.size} assignee(s)`);
        setAddingAssignees(false);
        setSelectedIds(new Set());
      },
      onError: (err) => toast.error(err.message),
    });
  };

  const handleRemoveAssignee = (userId: string, name: string) => {
    const remaining = assignees
      .filter((a) => a.id !== userId)
      .map((a) => a.id);
    setAssignees.mutate(remaining, {
      onSuccess: () => toast.success(`Removed ${name}`),
      onError: (err) => toast.error(err.message),
    });
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="text-base flex items-center gap-2">
            <Users className="size-4" />
            {poolLabel} Pool
            {assignees.length > 0 && (
              <Badge variant="pill" className="ml-1">
                {assignees.length}
              </Badge>
            )}
          </CardTitle>
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setAddingAssignees(!addingAssignees);
              setSelectedIds(new Set());
            }}
          >
            {addingAssignees ? (
              <>
                <X className="size-4 mr-1" /> Cancel
              </>
            ) : (
              <>
                <UserPlus className="size-4 mr-1" /> Add
              </>
            )}
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {assigneesLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
          </div>
        ) : assignees.length === 0 && !addingAssignees ? (
          <p className="text-[13px] text-muted-foreground text-center py-4">
            No {poolLabel.toLowerCase()} assigned yet.
          </p>
        ) : (
          <div className="space-y-2">
            {assignees.map((a) => (
              <div
                key={a.id}
                className="flex items-center justify-between py-1.5 px-2 rounded hover:bg-muted/50"
              >
                <div className="flex items-center gap-2">
                  <span className="text-[13px] font-medium">
                    {a.display_name}
                  </span>
                  <Badge variant="inline" className="text-[10px]">
                    {a.role}
                  </Badge>
                </div>
                <div className="flex items-center gap-3">
                  {a.total_assigned > 0 && (
                    <span className="text-[12px] text-muted-foreground">
                      {a.completed_count}/{a.total_assigned}
                    </span>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-6 w-6 p-0 text-muted-foreground hover:text-destructive"
                    onClick={() => handleRemoveAssignee(a.id, a.display_name)}
                  >
                    <X className="size-3" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Add assignees panel */}
        {addingAssignees && (
          <div className="mt-3 border-t border-border pt-3 space-y-2">
            {availableUsers.length === 0 ? (
              <p className="text-[12px] text-muted-foreground">
                No eligible users available to add.
              </p>
            ) : (
              <>
                <div className="max-h-[160px] overflow-y-auto space-y-1">
                  {availableUsers.map((u: User) => (
                    <label
                      key={u.id}
                      className="flex items-center gap-2 px-2 py-1.5 rounded hover:bg-muted/50 cursor-pointer text-[13px]"
                    >
                      <Checkbox
                        checked={selectedIds.has(u.id)}
                        onCheckedChange={() => toggleUser(u.id)}
                      />
                      <span>{u.display_name}</span>
                      <Badge variant="inline" className="text-[10px]">
                        {u.role}
                      </Badge>
                    </label>
                  ))}
                </div>
                <Button
                  size="sm"
                  variant="highlight"
                  disabled={selectedIds.size === 0 || setAssignees.isPending}
                  onClick={handleAddAssignees}
                >
                  Add {selectedIds.size} {poolLabel}
                </Button>
              </>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ---- Composition Wrapper (backwards compat) ----

interface AssignmentConfigSectionProps {
  taskId: string;
  taskType: string;
}

export function AssignmentConfigSection({
  taskId,
  taskType,
}: AssignmentConfigSectionProps) {
  return (
    <div className="space-y-4">
      <AssignmentSettingsCard taskId={taskId} taskType={taskType} />
      <AnnotatorPoolCard taskId={taskId} taskType={taskType} />
    </div>
  );
}
