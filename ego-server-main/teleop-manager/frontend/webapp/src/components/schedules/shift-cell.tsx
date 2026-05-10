import { Link } from "react-router-dom";
import { Crown, Users, User, AlertTriangle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { ShiftAssignment } from "@/lib/types";

export type CellDetail = "compact" | "medium" | "expanded";

interface ShiftCellProps {
  assignments: ShiftAssignment[];
  crossCategoryConflicts?: ShiftAssignment[];
  date: string;
  shiftType: string;
  onRemove: (assignmentId: string) => void;
  detail?: CellDetail;
}

export function ShiftCell({ assignments, crossCategoryConflicts = [], date, shiftType, detail = "compact" }: ShiftCellProps) {
  const managers = assignments.filter(
    (a) => a.operator_role === "manager" || a.operator_role === "admin",
  );
  const operators = assignments.filter(
    (a) => a.operator_role !== "manager" && a.operator_role !== "admin",
  );

  const firstManager = managers[0];
  const managerName = firstManager
    ? firstManager.operator_name ?? firstManager.operator_id.slice(0, 6)
    : null;

  const hasAssignments = assignments.length > 0;

  // Find which of our assigned operators also appear in cross-category conflicts
  const assignedIds = new Set(assignments.map((a) => a.operator_id));
  const conflictingAssignments = crossCategoryConflicts.filter((c) => assignedIds.has(c.operator_id));
  const hasConflicts = conflictingAssignments.length > 0;

  const minHeight = detail === "expanded" ? "min-h-[140px]" : detail === "medium" ? "min-h-[100px]" : "min-h-[72px]";

  return (
    <Link
      to={`/schedules/${date}/${shiftType}`}
      className={`relative block ${minHeight} rounded-md border bg-card p-2 cursor-pointer hover:border-highlight/30 transition-colors ${
        hasConflicts ? "border-orange-500/50" : "border-border/50"
      }`}
    >
      {hasConflicts && (
        <Tooltip>
          <TooltipTrigger asChild>
            <div className="absolute top-1 right-1 z-10">
              <AlertTriangle className="size-3.5 text-orange-500" />
            </div>
          </TooltipTrigger>
          <TooltipContent side="top" className="max-w-[200px]">
            <p className="text-[11px]">
              {conflictingAssignments.map((c) => c.operator_name ?? c.operator_id.slice(0, 6)).join(", ")}
              {" "}also in <span className="font-medium">{conflictingAssignments[0]?.category}</span>
            </p>
          </TooltipContent>
        </Tooltip>
      )}
      {!hasAssignments ? (
        <div className="flex items-center justify-center h-full text-[11px] text-muted-foreground/40">
          &mdash;
        </div>
      ) : detail === "expanded" ? (
        <ExpandedContent managers={managers} operators={operators} managerName={managerName} />
      ) : detail === "medium" ? (
        <MediumContent managers={managers} operators={operators} managerName={managerName} />
      ) : (
        <CompactContent managers={managers} operators={operators} managerName={managerName} />
      )}
    </Link>
  );
}

function CompactContent({
  managers,
  operators,
  managerName,
}: {
  managers: ShiftAssignment[];
  operators: ShiftAssignment[];
  managerName: string | null;
}) {
  return (
    <div className="flex flex-col gap-1">
      {managerName ? (
        <div className="flex items-center gap-1 text-[11px] font-medium text-foreground/80">
          <Crown className="size-3 text-amber-500 shrink-0" />
          <span className="truncate">{managerName}</span>
        </div>
      ) : (
        <div className="text-[10px] text-muted-foreground/50 italic">No manager</div>
      )}
      {managers.length > 1 && (
        <div className="text-[10px] text-muted-foreground pl-4">+{managers.length - 1} more</div>
      )}
      <div className="flex items-center gap-1 text-[10px] text-muted-foreground">
        <Users className="size-3 shrink-0" />
        <span>{operators.length} {operators.length === 1 ? "operator" : "operators"}</span>
      </div>
    </div>
  );
}

function MediumContent({
  managers,
  operators,
  managerName,
}: {
  managers: ShiftAssignment[];
  operators: ShiftAssignment[];
  managerName: string | null;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      {/* Manager line */}
      {managerName ? (
        <div className="flex items-center gap-1 text-[11px] font-medium text-foreground/80">
          <Crown className="size-3 text-amber-500 shrink-0" />
          <span className="truncate">{managerName}</span>
          {managers.length > 1 && (
            <span className="text-[10px] text-muted-foreground ml-0.5">+{managers.length - 1}</span>
          )}
        </div>
      ) : (
        <div className="text-[10px] text-muted-foreground/50 italic">No manager</div>
      )}
      {/* Operator names */}
      {operators.length > 0 ? (
        <div className="flex flex-col gap-0.5">
          {operators.slice(0, 4).map((a) => (
            <div key={a.id} className="flex items-center gap-1 text-[10px] text-muted-foreground">
              <User className="size-2.5 shrink-0" />
              <span className="truncate">{a.operator_name ?? a.operator_id.slice(0, 6)}</span>
            </div>
          ))}
          {operators.length > 4 && (
            <div className="text-[10px] text-muted-foreground/60 pl-3.5">+{operators.length - 4} more</div>
          )}
        </div>
      ) : (
        <div className="text-[10px] text-muted-foreground/40 italic">No operators</div>
      )}
    </div>
  );
}

function ExpandedContent({
  managers,
  operators,
  managerName,
}: {
  managers: ShiftAssignment[];
  operators: ShiftAssignment[];
  managerName: string | null;
}) {
  return (
    <div className="flex flex-col gap-2">
      {/* Managers section */}
      <div>
        <div className="text-[9px] uppercase tracking-wider text-muted-foreground/60 font-semibold mb-1">
          Managers
        </div>
        {managers.length > 0 ? (
          <div className="flex flex-col gap-0.5">
            {managers.map((a) => (
              <div key={a.id} className="flex items-center gap-1.5 text-[11px] font-medium text-foreground/80">
                <Crown className="size-3 text-amber-500 shrink-0" />
                <span className="truncate">{a.operator_name ?? a.operator_id.slice(0, 6)}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="text-[10px] text-muted-foreground/50 italic">None assigned</div>
        )}
      </div>

      {/* Operators section */}
      <div>
        <div className="text-[9px] uppercase tracking-wider text-muted-foreground/60 font-semibold mb-1">
          Operators ({operators.length})
        </div>
        {operators.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {operators.map((a) => (
              <Badge
                key={a.id}
                variant="pill"
                className="text-[10px] bg-purple-500/10 text-purple-600 dark:text-purple-400"
              >
                {a.operator_name ?? a.operator_id.slice(0, 6)}
              </Badge>
            ))}
          </div>
        ) : (
          <div className="text-[10px] text-muted-foreground/50 italic">None assigned</div>
        )}
      </div>

      {/* Collection count */}
      {(() => {
        const totalCollections = managers.concat(operators).reduce(
          (sum, a) => sum + (a.collections?.length ?? 0), 0,
        );
        return totalCollections > 0 ? (
          <div className="text-[10px] text-muted-foreground border-t border-border/40 pt-1 mt-0.5">
            {totalCollections} {totalCollections === 1 ? "collection" : "collections"} linked
          </div>
        ) : null;
      })()}
    </div>
  );
}
