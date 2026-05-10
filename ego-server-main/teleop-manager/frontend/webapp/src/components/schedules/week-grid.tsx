import { useMemo } from "react";
import { ShiftCell } from "./shift-cell";
import type { CellDetail } from "./shift-cell";
import { SHIFT_LABELS, DAY_LABELS } from "@/lib/types";
import type { ShiftAssignment, ShiftType } from "@/lib/types";

export type DayCount = 1 | 3 | 5 | 7;

interface WeekGridProps {
  weekStart: Date;
  assignments: ShiftAssignment[];
  crossCategoryConflicts?: ShiftAssignment[];
  shiftLabels?: Record<string, { label: string; time: string }>;
  onRemoveAssignment: (assignmentId: string) => void;
  dayCount?: DayCount;
  /** Index of the focused day within the week (0=Mon). Used for 1/3/5-day views. */
  focusDay?: number;
}

const SHIFT_ORDER: ShiftType[] = ["morning", "afternoon", "night"];

function toISODate(d: Date): string {
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function getDetail(dayCount: DayCount): CellDetail {
  if (dayCount === 1) return "expanded";
  if (dayCount === 3) return "medium";
  return "compact";
}

const FULL_DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;

export function WeekGrid({
  weekStart,
  assignments,
  crossCategoryConflicts = [],
  shiftLabels,
  onRemoveAssignment,
  dayCount = 7,
  focusDay = 0,
}: WeekGridProps) {
  const labels = shiftLabels ?? SHIFT_LABELS;

  // Build a conflict lookup: "date|shiftType" -> list of conflicting assignments
  const conflictMap = useMemo(() => {
    const map = new Map<string, ShiftAssignment[]>();
    for (const c of crossCategoryConflicts) {
      const key = `${c.date}|${c.shift_type}`;
      const list = map.get(key) ?? [];
      list.push(c);
      map.set(key, list);
    }
    return map;
  }, [crossCategoryConflicts]);
  const allDays = Array.from({ length: 7 }, (_, i) => {
    const d = new Date(weekStart);
    d.setDate(d.getDate() + i);
    return d;
  });

  // Compute visible range centered around focusDay
  const startIdx = Math.max(0, Math.min(focusDay, 7 - dayCount));
  const days = allDays.slice(startIdx, startIdx + dayCount);

  const detail = getDetail(dayCount);

  function getAssignments(date: string, shiftType: ShiftType) {
    return assignments.filter((a) => a.date === date && a.shift_type === shiftType);
  }

  const colTemplate =
    dayCount === 1
      ? "grid-cols-[80px_1fr]"
      : dayCount === 3
        ? "grid-cols-[80px_repeat(3,1fr)]"
        : dayCount === 5
          ? "grid-cols-[80px_repeat(5,1fr)]"
          : "grid-cols-[80px_repeat(7,1fr)]";

  return (
    <div className="overflow-x-auto">
      <div className={`grid ${colTemplate} gap-px min-w-[400px]`}>
        {/* Header row */}
        <div />
        {days.map((d, i) => {
          const dayIdx = startIdx + i;
          return (
          <div key={dayIdx} className="text-center py-1.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              {dayCount <= 3 ? FULL_DAY_NAMES[dayIdx] : DAY_LABELS[dayIdx]}
            </div>
            <div className="text-[12px] text-muted-foreground">
              {d.toLocaleDateString(undefined, { month: "short", day: "numeric" })}
            </div>
          </div>
          );
        })}

        {/* Shift rows */}
        {SHIFT_ORDER.map((shiftType) => (
          <>
            <div
              key={`label-${shiftType}`}
              className="flex flex-col justify-center pr-2 text-right"
            >
              <div className="text-[11px] font-semibold">{(labels[shiftType] ?? SHIFT_LABELS[shiftType]).label}</div>
              <div className="text-[10px] text-muted-foreground">{(labels[shiftType] ?? SHIFT_LABELS[shiftType]).time}</div>
            </div>
            {days.map((d, i) => {
              const dateStr = toISODate(d);
              const cellConflicts = conflictMap.get(`${dateStr}|${shiftType}`) ?? [];
              return (
                <ShiftCell
                  key={`${dateStr}-${shiftType}`}
                  assignments={getAssignments(dateStr, shiftType)}
                  crossCategoryConflicts={cellConflicts}
                  date={dateStr}
                  shiftType={shiftType}
                  onRemove={onRemoveAssignment}
                  detail={detail}
                />
              );
            })}
          </>
        ))}
      </div>
    </div>
  );
}
