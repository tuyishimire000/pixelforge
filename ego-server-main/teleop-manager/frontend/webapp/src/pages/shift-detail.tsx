import { useState } from "react";
import { useParams, Navigate } from "react-router-dom";
import { Plus, X, UserPlus } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ShiftDetailHeader } from "@/components/schedules/shift-detail-header";
import { ShiftStatsRow } from "@/components/schedules/shift-stats-row";
import { ShiftPlanCard } from "@/components/schedules/shift-plan-card";
import { AddPlanDialog } from "@/components/schedules/add-plan-dialog";
import { AssignOperatorDialog } from "@/components/schedules/assign-operator-dialog";
import {
  useShiftDetail,
  useCreateShiftPlan,
  useUpdateShiftPlan,
  useDeleteShiftPlan,
  useSetPlanOperators,
  useSetShiftOperators,
  useDeleteAssignment,
} from "@/lib/api/schedules";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { toast } from "sonner";
import type { ShiftType } from "@/lib/types";
import { SHIFT_LABELS } from "@/lib/types";

const VALID_SHIFT_TYPES = new Set(["morning", "afternoon", "night"]);

export function ShiftDetailPage() {
  const { date, shiftType } = useParams<{ date: string; shiftType: string }>();

  if (!date || !shiftType || !VALID_SHIFT_TYPES.has(shiftType)) {
    return <Navigate to="/schedules" replace />;
  }

  return <ShiftDetailContent date={date} shiftType={shiftType as ShiftType} />;
}

function ShiftDetailContent({ date, shiftType }: { date: string; shiftType: ShiftType }) {
  const { data, isLoading } = useShiftDetail(date, shiftType);

  const createPlan = useCreateShiftPlan();
  const updatePlan = useUpdateShiftPlan();
  const deletePlan = useDeleteShiftPlan();
  const setPlanOperators = useSetPlanOperators();
  const setShiftOperators = useSetShiftOperators();
  const deleteAssignment = useDeleteAssignment();

  const [addPlanOpen, setAddPlanOpen] = useState(false);
  const [assignOperatorOpen, setAssignOperatorOpen] = useState(false);

  const d = new Date(date + "T00:00:00");
  const shortDate = d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });

  useBreadcrumb([
    { label: "Schedules", href: "/schedules" },
    { label: `${shortDate} — ${SHIFT_LABELS[shiftType].label}` },
  ]);

  const plans = data?.plans ?? [];
  const assignments = data?.assignments ?? [];
  const crossCategoryConflicts = data?.cross_category_conflicts ?? [];

  function handleAddPlan(collectionId: string, targetEpisodes: number) {
    createPlan.mutate(
      { date, shift_type: shiftType, collection_id: collectionId, target_episodes: targetEpisodes },
      {
        onSuccess: () => toast.success("Task added to shift"),
        onError: (err) => toast.error(err.message || "Failed to add task"),
      },
    );
  }

  function handleUpdateTarget(planId: string, target: number) {
    updatePlan.mutate(
      { id: planId, target_episodes: target },
      {
        onSuccess: () => toast.success("Target updated"),
        onError: () => toast.error("Failed to update target"),
      },
    );
  }

  function handleDeletePlan(planId: string) {
    deletePlan.mutate(planId, {
      onSuccess: () => toast.success("Task removed from shift"),
      onError: () => toast.error("Failed to remove task"),
    });
  }

  function handleSetPlanOperators(planId: string, operatorIds: string[]) {
    setPlanOperators.mutate(
      { planId, operatorIds },
      {
        onSuccess: () => toast.success("Operators updated"),
        onError: () => toast.error("Failed to update operators"),
      },
    );
  }

  function handleSetShiftOperators(operatorIds: string[]) {
    setShiftOperators.mutate(
      { date, shiftType, operatorIds },
      {
        onSuccess: () => toast.success("Operators updated"),
        onError: (err) => toast.error(err.message || "Failed to update operators"),
      },
    );
  }

  function handleRemoveAssignment(assignmentId: string) {
    deleteAssignment.mutate(assignmentId, {
      onSuccess: () => toast.success("Operator removed from shift"),
      onError: () => toast.error("Failed to remove operator"),
    });
  }

  if (isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-16 w-96" />
        <div className="grid grid-cols-4 gap-3">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-20" />
          ))}
        </div>
        <Skeleton className="h-48" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <ShiftDetailHeader date={date} shiftType={shiftType} />

      <ShiftStatsRow plans={plans} assignments={assignments} />

      {/* Operators Roster */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-[16px] font-semibold">Operators</h2>
          <Button
            variant="outline"
            size="sm"
            className="text-[12px] gap-1"
            onClick={() => setAssignOperatorOpen(true)}
          >
            <UserPlus className="size-3.5" />
            Add Operator
          </Button>
        </div>
        {assignments.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {assignments.map((a) => (
              <Badge
                key={a.id}
                variant="pill"
                className={`text-[11px] pr-0.5 gap-0.5 ${
                  a.source === "template"
                    ? "bg-blue-500/10 text-blue-600 dark:text-blue-400"
                    : "bg-purple-500/10 text-purple-600 dark:text-purple-400"
                }`}
              >
                {a.operator_name ?? a.operator_id.slice(0, 6)}
                <button
                  className="ml-0.5 rounded-full p-0.5 hover:bg-foreground/10"
                  onClick={() => handleRemoveAssignment(a.id)}
                >
                  <X className="size-2.5" />
                </button>
              </Badge>
            ))}
          </div>
        ) : (
          <p className="text-[12px] text-muted-foreground">No operators assigned to this shift</p>
        )}
      </div>

      {/* Planned Tasks */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-[16px] font-semibold">Planned Tasks</h2>
          <Button
            variant="outline"
            size="sm"
            className="text-[12px] gap-1"
            onClick={() => setAddPlanOpen(true)}
          >
            <Plus className="size-3.5" />
            Add Task
          </Button>
        </div>
        {plans.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {plans.map((plan) => (
              <ShiftPlanCard
                key={plan.id}
                plan={plan}
                onUpdateTarget={handleUpdateTarget}
                onDelete={handleDeletePlan}
                onSetOperators={handleSetPlanOperators}
              />
            ))}
          </div>
        ) : (
          <div className="border border-dashed border-border/50 rounded-lg p-8 text-center">
            <p className="text-[13px] text-muted-foreground">No tasks planned for this shift</p>
            <Button
              variant="outline"
              size="sm"
              className="mt-3 text-[12px]"
              onClick={() => setAddPlanOpen(true)}
            >
              <Plus className="size-3.5 mr-1" />
              Add First Task
            </Button>
          </div>
        )}
      </div>

      {/* Dialogs */}
      <AddPlanDialog
        open={addPlanOpen}
        onOpenChange={setAddPlanOpen}
        date={date}
        shiftType={shiftType}
        existingCollectionIds={plans.map((p) => p.collection_id)}
        onAdd={handleAddPlan}
      />

      <AssignOperatorDialog
        open={assignOperatorOpen}
        onOpenChange={setAssignOperatorOpen}
        date={date}
        shiftType={shiftType}
        existing={assignments}
        crossCategoryConflicts={crossCategoryConflicts}
        onSave={handleSetShiftOperators}
      />
    </div>
  );
}
