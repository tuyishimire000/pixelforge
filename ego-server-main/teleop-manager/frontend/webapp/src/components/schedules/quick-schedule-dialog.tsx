import { useState, useMemo } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { AlertTriangle, Check, Search, X } from "lucide-react";
import { useUsers } from "@/lib/api/collections";
import { useBulkCreateAssignments, useDeleteAssignment } from "@/lib/api/schedules";
import { getSchedulableUsers } from "@/lib/schedule-utils";
import { DAY_LABELS, SHIFT_LABELS } from "@/lib/types";
import type { ShiftAssignment, ShiftCategory, ShiftType, User } from "@/lib/types";
import { cn } from "@/lib/utils";
import { toast } from "sonner";

const SHIFT_ORDER: ShiftType[] = ["morning", "afternoon", "night"];

interface QuickScheduleDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  weekStart: Date;
  assignments: ShiftAssignment[];
  /** Assignments from other categories for the same week (for conflict indicators). */
  crossCategoryConflicts?: ShiftAssignment[];
  roleFilter?: "manager" | "operator";
  category?: ShiftCategory;
}

function toISODate(d: Date): string {
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function getWeekDates(weekStart: Date): string[] {
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(weekStart);
    d.setDate(weekStart.getDate() + i);
    return toISODate(d);
  });
}

type CellKey = `${string}|${ShiftType}`;

function cellKey(date: string, shift: ShiftType): CellKey {
  return `${date}|${shift}`;
}

export function QuickScheduleDialog({
  open,
  onOpenChange,
  weekStart,
  assignments,
  crossCategoryConflicts = [],
  roleFilter,
  category = "teleop",
}: QuickScheduleDialogProps) {
  const { data: users, isLoading: usersLoading } = useUsers();
  const bulkCreate = useBulkCreateAssignments();
  const deleteAssignment = useDeleteAssignment();

  const [search, setSearch] = useState("");
  const [selectedUserIds, setSelectedUserIds] = useState<Set<string>>(new Set());
  const [toggled, setToggled] = useState<Set<CellKey>>(new Set());
  const [saving, setSaving] = useState(false);

  const weekDates = useMemo(() => getWeekDates(weekStart), [weekStart]);
  const allSchedulable = getSchedulableUsers(users ?? []);
  const operators = roleFilter
    ? allSchedulable.filter((u) =>
        roleFilter === "manager"
          ? u.role === "manager" || u.role === "admin"
          : u.role === "operator",
      )
    : allSchedulable;
  const opMap = Object.fromEntries((users ?? []).map((u: User) => [u.id, u.display_name]));

  const filtered = search
    ? operators.filter(
        (u) =>
          u.display_name.toLowerCase().includes(search.toLowerCase()) ||
          u.email.toLowerCase().includes(search.toLowerCase()),
      )
    : operators;

  // Per-user existing assignment maps
  const perUserExistingMap = useMemo(() => {
    const outer = new Map<string, Map<CellKey, ShiftAssignment>>();
    for (const a of assignments) {
      if (!outer.has(a.operator_id)) outer.set(a.operator_id, new Map());
      outer.get(a.operator_id)!.set(cellKey(a.date, a.shift_type), a);
    }
    return outer;
  }, [assignments]);

  // Build cross-category conflict set: operator_id -> set of "date|shiftType" keys
  const conflictsByOperator = useMemo(() => {
    const map = new Map<string, Set<CellKey>>();
    for (const c of crossCategoryConflicts) {
      if (!map.has(c.operator_id)) map.set(c.operator_id, new Set());
      map.get(c.operator_id)!.add(cellKey(c.date, c.shift_type));
    }
    return map;
  }, [crossCategoryConflicts]);

  function toggleUser(userId: string) {
    setSelectedUserIds((prev) => {
      const next = new Set(prev);
      if (next.has(userId)) {
        next.delete(userId);
      } else {
        next.add(userId);
      }
      // When exactly one user is selected, pre-fill from their existing assignments
      if (next.size === 1) {
        const soloId = [...next][0];
        const existing = assignments.filter((a) => a.operator_id === soloId);
        setToggled(new Set<CellKey>(existing.map((a) => cellKey(a.date, a.shift_type))));
      } else if (next.size === 0) {
        setToggled(new Set());
      }
      return next;
    });
  }

  function toggleCell(date: string, shift: ShiftType) {
    const key = cellKey(date, shift);
    setToggled((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function applyPreset(preset: "weekday-am" | "weekday-pm" | "all-weekdays" | "clear") {
    if (preset === "clear") {
      setToggled(new Set());
      return;
    }
    const next = new Set(toggled);
    const weekdayDates = weekDates.slice(0, 5); // Mon-Fri
    if (preset === "weekday-am") {
      for (const d of weekdayDates) next.add(cellKey(d, "morning"));
    } else if (preset === "weekday-pm") {
      for (const d of weekdayDates) next.add(cellKey(d, "afternoon"));
    } else if (preset === "all-weekdays") {
      for (const d of weekdayDates) {
        next.add(cellKey(d, "morning"));
        next.add(cellKey(d, "afternoon"));
        next.add(cellKey(d, "night"));
      }
    }
    setToggled(next);
  }

  async function handleSave() {
    if (selectedUserIds.size === 0) return;
    setSaving(true);

    try {
      let totalCreated = 0;
      let totalDeleted = 0;
      let totalConflicts = 0;

      for (const userId of selectedUserIds) {
        const userMap = perUserExistingMap.get(userId) ?? new Map<CellKey, ShiftAssignment>();
        const existingKeys = new Set(userMap.keys());

        // Cells to create for this user
        const toCreateKeys: CellKey[] = [];
        for (const key of toggled) {
          if (!existingKeys.has(key)) toCreateKeys.push(key);
        }

        // Cells to delete for this user
        const toDeleteIds: string[] = [];
        for (const key of existingKeys) {
          if (!toggled.has(key)) {
            const a = userMap.get(key);
            if (a) toDeleteIds.push(a.id);
          }
        }

        for (const id of toDeleteIds) {
          await deleteAssignment.mutateAsync(id);
        }
        totalDeleted += toDeleteIds.length;

        if (toCreateKeys.length > 0) {
          const items = toCreateKeys.map((key) => {
            const [date, shift_type] = key.split("|") as [string, ShiftType];
            return { date, shift_type, operator_id: userId, category };
          });
          const result = await bulkCreate.mutateAsync({ assignments: items });
          totalCreated += result.created.length;
          totalConflicts += result.conflicts?.length ?? 0;
        }
      }

      if (totalCreated > 0 || totalDeleted > 0) {
        const parts: string[] = [];
        if (totalCreated > 0) parts.push(`${totalCreated} shifts added`);
        if (totalDeleted > 0) parts.push(`${totalDeleted} removed`);
        toast.success(parts.join(", "));
      } else {
        toast.info("No changes");
      }

      // Show conflict warnings from bulk create responses
      if (totalConflicts > 0) {
        toast.warning(`${totalConflicts} shift(s) skipped — operator already in another category`);
      }

      onOpenChange(false);
    } catch {
      toast.error("Failed to save schedule");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl p-0 gap-0">
        <DialogHeader className="px-5 pt-5 pb-3">
          <DialogTitle className="text-base">
            Schedule {roleFilter === "manager" ? "Managers" : roleFilter === "operator" ? "Operators" : "People"}
          </DialogTitle>
          <p className="text-[12px] text-muted-foreground">
            Select {roleFilter === "manager" ? "managers" : roleFilter === "operator" ? "operators" : "people"}, then toggle their shifts for the week
          </p>
        </DialogHeader>

        <div className="flex border-t border-border/60 h-[420px]">
          {/* Left panel — People */}
          <div className="w-[220px] shrink-0 border-r border-border/60 flex flex-col">
            <div className="p-3 pb-2 space-y-2">
              <div className="relative">
                <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                <Input
                  className="pl-7 pr-7 h-7 text-[12px]"
                  placeholder="Search..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                {search && (
                  <button
                    className="absolute right-2 top-1/2 -translate-y-1/2"
                    onClick={() => setSearch("")}
                  >
                    <X className="size-3 text-muted-foreground" />
                  </button>
                )}
              </div>
              <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground">
                <button className="hover:text-foreground" onClick={() => setSelectedUserIds(new Set(operators.map((o) => o.id)))}>
                  All
                </button>
                <span>/</span>
                <button className="hover:text-foreground" onClick={() => { setSelectedUserIds(new Set()); setToggled(new Set()); }}>
                  None
                </button>
                <span className="ml-auto">{selectedUserIds.size} sel.</span>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto min-h-0">
              {usersLoading ? (
                <div className="p-3 space-y-2">
                  {[1, 2, 3].map((i) => <Skeleton key={i} className="h-6" />)}
                </div>
              ) : filtered.length === 0 ? (
                <p className="text-[11px] text-muted-foreground text-center py-6">No people found</p>
              ) : (
                filtered.map((u) => {
                  const isSelected = selectedUserIds.has(u.id);
                  return (
                    <button
                      key={u.id}
                      className={cn(
                        "flex items-center gap-2 w-full px-3 py-1.5 text-left text-[12px] transition-colors",
                        isSelected
                          ? "bg-primary/5"
                          : "hover:bg-muted/40",
                      )}
                      onClick={() => toggleUser(u.id)}
                    >
                      <Checkbox
                        checked={isSelected}
                        className="size-3.5 pointer-events-none shrink-0"
                        tabIndex={-1}
                      />
                      <span className={cn("truncate", isSelected && "font-medium")}>{u.display_name}</span>
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {/* Right panel — Grid */}
          <div className="flex-1 min-w-0 flex flex-col">
            {selectedUserIds.size === 0 ? (
              <div className="flex-1 flex items-center justify-center">
                <p className="text-[13px] text-muted-foreground/60">Select people to schedule</p>
              </div>
            ) : (
              <div className="p-4 flex flex-col h-full">
                {/* Header with count + presets */}
                <div className="flex items-center justify-between mb-4">
                  <p className="text-[13px] font-medium">
                    {selectedUserIds.size} {selectedUserIds.size === 1 ? "person" : "people"}
                    {selectedUserIds.size <= 3 && (
                      <span className="text-muted-foreground font-normal">
                        {" "}&mdash; {[...selectedUserIds].map((id) => opMap[id] ?? id.slice(0, 6)).join(", ")}
                      </span>
                    )}
                  </p>
                  <div className="flex gap-0.5">
                    {(["weekday-am", "weekday-pm", "all-weekdays", "clear"] as const).map((preset) => (
                      <button
                        key={preset}
                        className="px-2 py-0.5 rounded text-[10px] text-muted-foreground hover:text-foreground hover:bg-muted/60 transition-colors"
                        onClick={() => applyPreset(preset)}
                      >
                        {preset === "weekday-am" ? "AM" : preset === "weekday-pm" ? "PM" : preset === "all-weekdays" ? "All" : "Clear"}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Grid — fixed cell heights, no flex stretch */}
                <div className="grid grid-cols-[52px_repeat(7,1fr)] gap-1.5">
                  {/* Header row */}
                  <div />
                  {weekDates.map((d, i) => (
                    <div key={d} className="text-center pb-1">
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                        {DAY_LABELS[i]}
                      </div>
                      <div className="text-[10px] text-muted-foreground/60">
                        {new Date(d + "T00:00:00").getDate()}
                      </div>
                    </div>
                  ))}

                  {/* Shift rows */}
                  {SHIFT_ORDER.map((shift) => (
                    <>
                      <div
                        key={`label-${shift}`}
                        className="flex items-center justify-end pr-2 h-14"
                      >
                        <span className="text-[10px] font-medium text-muted-foreground">{SHIFT_LABELS[shift].label}</span>
                      </div>
                      {weekDates.map((d) => {
                        const key = cellKey(d, shift);
                        const isToggled = toggled.has(key);
                        let isFromTemplate = false;
                        let hasConflict = false;
                        for (const uid of selectedUserIds) {
                          const a = perUserExistingMap.get(uid)?.get(key);
                          if (a?.source === "template") { isFromTemplate = true; }
                          if (conflictsByOperator.get(uid)?.has(key)) { hasConflict = true; }
                        }

                        return (
                          <button
                            key={key}
                            className={cn(
                              "relative h-14 rounded-lg border transition-all flex items-center justify-center",
                              hasConflict && !isToggled && "border-orange-500/40",
                              isToggled
                                ? hasConflict
                                  ? "bg-orange-500/15 border-orange-500/40 text-orange-500"
                                  : isFromTemplate
                                    ? "bg-blue-500/15 border-blue-500/30 text-blue-500 dark:text-blue-400"
                                    : "bg-purple-500/15 border-purple-500/30 text-purple-500 dark:text-purple-400"
                                : "border-border/40 hover:border-border hover:bg-muted/30",
                            )}
                            onClick={() => toggleCell(d, shift)}
                          >
                            {isToggled && <Check className="size-4" />}
                            {hasConflict && (
                              <AlertTriangle className="absolute top-1 right-1 size-3 text-orange-500" />
                            )}
                          </button>
                        );
                      })}
                    </>
                  ))}
                </div>

                {/* Footer pinned to bottom */}
                <div className="flex justify-end gap-2 mt-auto pt-4">
                  <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
                    Cancel
                  </Button>
                  <Button variant="highlight" size="sm" disabled={saving} onClick={handleSave}>
                    {saving ? "Saving..." : "Save"}
                  </Button>
                </div>
              </div>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
