import { useState } from "react";
import { Trash2, Users } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Input } from "@/components/ui/input";
import { PlanOperatorSelector } from "./plan-operator-selector";
import type { ShiftPlan } from "@/lib/types";

interface ShiftPlanCardProps {
  plan: ShiftPlan;
  onUpdateTarget: (planId: string, target: number) => void;
  onDelete: (planId: string) => void;
  onSetOperators: (planId: string, operatorIds: string[]) => void;
}

function formatDuration(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  if (h === 0) return `${m}m`;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

export function ShiftPlanCard({
  plan,
  onUpdateTarget,
  onDelete,
  onSetOperators,
}: ShiftPlanCardProps) {
  const [editingTarget, setEditingTarget] = useState(false);
  const [targetValue, setTargetValue] = useState(String(plan.target_episodes));
  const [operatorSelectorOpen, setOperatorSelectorOpen] = useState(false);

  const progress =
    plan.target_episodes > 0
      ? Math.min(100, Math.round((plan.completed_episodes / plan.target_episodes) * 100))
      : 0;

  function commitTarget() {
    const n = parseInt(targetValue, 10);
    if (!isNaN(n) && n >= 0 && n !== plan.target_episodes) {
      onUpdateTarget(plan.id, n);
    }
    setEditingTarget(false);
  }

  return (
    <Card>
      <CardContent className="p-4 space-y-3">
        {/* Header */}
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[14px] font-semibold truncate">
              {plan.collection_name ?? plan.collection_id.slice(0, 8)}
            </div>
            {plan.task_name && (
              <div className="text-[11px] text-muted-foreground truncate">{plan.task_name}</div>
            )}
          </div>
          <Button
            variant="ghost"
            size="sm"
            className="shrink-0 text-muted-foreground hover:text-destructive"
            onClick={() => onDelete(plan.id)}
          >
            <Trash2 className="size-3.5" />
          </Button>
        </div>

        {/* Progress */}
        <div className="space-y-1">
          <div className="flex items-center justify-between text-[12px]">
            <span className="text-muted-foreground">
              {plan.completed_episodes} completed
            </span>
            <span className="text-muted-foreground">
              Target:{" "}
              {editingTarget ? (
                <Input
                  type="number"
                  min={0}
                  className="inline-block w-16 h-5 text-[12px] px-1"
                  value={targetValue}
                  onChange={(e) => setTargetValue(e.target.value)}
                  onBlur={commitTarget}
                  onKeyDown={(e) => e.key === "Enter" && commitTarget()}
                  autoFocus
                />
              ) : (
                <button
                  className="font-semibold hover:underline"
                  onClick={() => {
                    setTargetValue(String(plan.target_episodes));
                    setEditingTarget(true);
                  }}
                >
                  {plan.target_episodes}
                </button>
              )}
            </span>
          </div>
          <Progress value={progress} className="h-1.5" />
        </div>

        {/* Duration */}
        {plan.total_duration_secs > 0 && (
          <div className="text-[11px] text-muted-foreground">
            {formatDuration(plan.total_duration_secs)} recorded
          </div>
        )}

        {/* Operators */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-muted-foreground">Operators</span>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 text-[11px] gap-1"
              onClick={() => setOperatorSelectorOpen(true)}
            >
              <Users className="size-3" />
              Assign
            </Button>
          </div>
          {plan.operators.length > 0 ? (
            <div className="flex flex-wrap gap-1">
              {plan.operators.map((o) => (
                <Badge
                  key={o.id}
                  variant="pill"
                  className="text-[10px] bg-purple-500/10 text-purple-600 dark:text-purple-400"
                >
                  {o.operator_name ?? o.operator_id.slice(0, 6)}
                </Badge>
              ))}
            </div>
          ) : (
            <div className="text-[11px] text-muted-foreground/50">No operators assigned</div>
          )}
        </div>

        {/* Operator selector */}
        <PlanOperatorSelector
          open={operatorSelectorOpen}
          onOpenChange={setOperatorSelectorOpen}
          currentOperatorIds={plan.operators.map((o) => o.operator_id)}
          onSave={(ids) => onSetOperators(plan.id, ids)}
        />
      </CardContent>
    </Card>
  );
}
