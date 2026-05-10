import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { Search, X, AlertTriangle } from "lucide-react";
import { useUsers } from "@/lib/api/collections";
import { getSchedulableUsers } from "@/lib/schedule-utils";
import { SHIFT_LABELS, DAY_LABELS } from "@/lib/types";
import type { ShiftAssignment, ShiftType } from "@/lib/types";

interface AssignOperatorDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  date: string;
  shiftType: ShiftType;
  existing: ShiftAssignment[];
  /** Assignments from other categories for the same shift slot. */
  crossCategoryConflicts?: ShiftAssignment[];
  onSave: (operatorIds: string[]) => void;
}

export function AssignOperatorDialog({
  open,
  onOpenChange,
  date,
  shiftType,
  existing,
  crossCategoryConflicts = [],
  onSave,
}: AssignOperatorDialogProps) {
  const { data: users, isLoading } = useUsers();
  const [selected, setSelected] = useState<Set<string>>(
    new Set(existing.map((a) => a.operator_id)),
  );
  const [search, setSearch] = useState("");

  // Reset selection when existing assignments change
  const [trackedIds, setTrackedIds] = useState(existing.map((a) => a.operator_id));
  const currentIds = existing.map((a) => a.operator_id);
  if (JSON.stringify(currentIds) !== JSON.stringify(trackedIds)) {
    setTrackedIds(currentIds);
    setSelected(new Set(currentIds));
  }

  const d = new Date(date + "T00:00:00");
  const dayLabel = DAY_LABELS[d.getDay() === 0 ? 6 : d.getDay() - 1];
  const dateLabel = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });

  const operators = getSchedulableUsers(users ?? []);

  // Map operator_id -> conflicting category for operators assigned in other categories
  const conflictMap = new Map<string, string>();
  for (const c of crossCategoryConflicts) {
    conflictMap.set(c.operator_id, c.category);
  }

  const filtered = search
    ? operators.filter(
        (u) =>
          u.display_name.toLowerCase().includes(search.toLowerCase()) ||
          u.email.toLowerCase().includes(search.toLowerCase()),
      )
    : operators;

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function handleSave() {
    onSave([...selected]);
    onOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle className="text-base">
            {SHIFT_LABELS[shiftType].label} - {dayLabel} {dateLabel}
          </DialogTitle>
          <p className="text-[12px] text-muted-foreground">{SHIFT_LABELS[shiftType].time}</p>
        </DialogHeader>

        <div className="relative">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <Input
            className="pl-7 pr-7 h-8 text-[13px]"
            placeholder="Search operators..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          {search && (
            <button
              className="absolute right-2 top-1/2 -translate-y-1/2"
              onClick={() => setSearch("")}
            >
              <X className="size-3.5 text-muted-foreground" />
            </button>
          )}
        </div>

        <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
          <button className="hover:text-foreground" onClick={() => setSelected(new Set(operators.map((o) => o.id)))}>
            All
          </button>
          <span>/</span>
          <button className="hover:text-foreground" onClick={() => setSelected(new Set())}>
            None
          </button>
          <span className="ml-auto">{selected.size} selected</span>
        </div>

        <div className="space-y-1 max-h-[300px] overflow-y-auto">
          {isLoading ? (
            [1, 2, 3].map((i) => <Skeleton key={i} className="h-8" />)
          ) : filtered.length === 0 ? (
            <p className="text-[12px] text-muted-foreground text-center py-4">No operators found</p>
          ) : (
            filtered.map((u) => {
              const conflictCat = conflictMap.get(u.id);
              return (
                <label
                  key={u.id}
                  className="flex items-center gap-2 p-2 rounded-md hover:bg-muted/50 cursor-pointer"
                >
                  <Checkbox
                    checked={selected.has(u.id)}
                    onCheckedChange={() => toggle(u.id)}
                  />
                  <span className="text-[13px] flex-1">{u.display_name}</span>
                  {conflictCat && (
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <AlertTriangle className="size-3.5 text-orange-500 shrink-0" />
                      </TooltipTrigger>
                      <TooltipContent side="left" className="text-[11px]">
                        Already in <span className="font-medium">{conflictCat}</span> this shift
                      </TooltipContent>
                    </Tooltip>
                  )}
                </label>
              );
            })
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="highlight" size="sm" onClick={handleSave}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
