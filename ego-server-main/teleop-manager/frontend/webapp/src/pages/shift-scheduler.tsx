import { useState } from "react";
import { Crown, LayoutTemplate, Play, Users, Monitor, Eye } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { WeekNavigator } from "@/components/schedules/week-navigator";
import { WeekGrid } from "@/components/schedules/week-grid";
import type { DayCount } from "@/components/schedules/week-grid";
import { TemplateManagerDialog } from "@/components/schedules/template-manager-dialog";
import { QuickScheduleDialog } from "@/components/schedules/quick-schedule-dialog";
import {
  useWeekSchedule,
  useApplyTemplate,
  useDeleteAssignment,
  useShiftTemplates,
  useScheduleConfig,
} from "@/lib/api/schedules";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { toast } from "sonner";

import type { ShiftCategory } from "@/lib/types";

function getMonday(): Date {
  const today = new Date();
  const day = today.getDay();
  const diff = day === 0 ? -6 : 1 - day;
  const monday = new Date(today);
  monday.setDate(today.getDate() + diff);
  monday.setHours(0, 0, 0, 0);
  return monday;
}

function toISODate(d: Date): string {
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

const DAY_COUNT_OPTIONS: { value: DayCount; label: string }[] = [
  { value: 1, label: "1 Day" },
  { value: 3, label: "3 Days" },
  { value: 5, label: "5 Days" },
  { value: 7, label: "Week" },
];

export function ShiftSchedulerPage() {
  const [weekStart, setWeekStart] = useState(getMonday);
  const [category, setCategory] = useState<ShiftCategory>("teleop");
  const weekStartStr = toISODate(weekStart);

  const { data: schedule, isLoading } = useWeekSchedule(weekStartStr, category);
  const { data: templates } = useShiftTemplates();
  const { data: scheduleConfig } = useScheduleConfig();
  const applyTemplate = useApplyTemplate();
  const deleteAssignment = useDeleteAssignment();

  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [quickScheduleOpen, setQuickScheduleOpen] = useState(false);
  const [quickScheduleRole, setQuickScheduleRole] = useState<"manager" | "operator">("operator");
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>("none");
  const [dayCount, setDayCount] = useState<DayCount>(7);
  const [focusDay, setFocusDay] = useState(0); // 0=Mon

  useBreadcrumb([{ label: "Schedules" }]);

  const assignments = schedule?.assignments ?? [];
  const crossCategoryConflicts = schedule?.cross_category_conflicts ?? [];

  function handleRemoveAssignment(assignmentId: string) {
    deleteAssignment.mutate(assignmentId, {
      onSuccess: () => toast.success("Assignment removed"),
      onError: () => toast.error("Failed to remove"),
    });
  }

  function handleApplyTemplate() {
    if (selectedTemplateId === "none") return;
    applyTemplate.mutate(
      { template_id: selectedTemplateId, week_start: weekStartStr },
      {
        onSuccess: (result) => {
          toast.success(`Applied: ${result.created.length} assignments created`);
          if (result.conflicts.length > 0) {
            toast.warning(
              `${result.conflicts.length} shift(s) skipped — operator already in another category`,
            );
          }
        },
        onError: (err) => toast.error(err.message || "Failed to apply template"),
      },
    );
  }

  function handleDayCountChange(count: DayCount) {
    setDayCount(count);
    // Clamp focus day to valid range
    if (focusDay > 7 - count) {
      setFocusDay(7 - count);
    }
  }

  const activeTemplates = (templates ?? []).filter((t) => t.is_active);

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-4">
          <div>
            <h1 className="font-serif text-[28px]">Shift Scheduler</h1>
            <p className="text-[13px] text-muted-foreground mt-1.5">
              Assign operators to shifts and manage weekly templates
              {scheduleConfig && scheduleConfig.facility_timezone !== "UTC" && (
                <span className="ml-2 text-[11px] text-muted-foreground/60">
                  ({scheduleConfig.facility_timezone})
                </span>
              )}
            </p>
          </div>

          {/* Category toggle */}
          <SegmentedControl value={category} onValueChange={(v) => setCategory(v as typeof category)}>
            <SegmentedControlItem value="teleop">
              <Monitor className="size-3.5" />
              Teleop
            </SegmentedControlItem>
            <SegmentedControlItem value="ego">
              <Eye className="size-3.5" />
              Ego
            </SegmentedControlItem>
          </SegmentedControl>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => { setQuickScheduleRole("manager"); setQuickScheduleOpen(true); }}>
            <Crown className="size-4 mr-1.5" />
            Schedule Managers
          </Button>
          <Button variant="outline" size="sm" onClick={() => { setQuickScheduleRole("operator"); setQuickScheduleOpen(true); }}>
            <Users className="size-4 mr-1.5" />
            Schedule Operators
          </Button>
          <Button variant="outline" size="sm" onClick={() => setTemplatesOpen(true)}>
            <LayoutTemplate className="size-4 mr-1.5" />
            Templates
          </Button>
        </div>
      </div>

      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <WeekNavigator weekStart={weekStart} onWeekChange={setWeekStart} />

          {/* Day count toggle */}
          <SegmentedControl value={String(dayCount)} onValueChange={(v) => handleDayCountChange(Number(v) as DayCount)}>
            {DAY_COUNT_OPTIONS.map((opt) => (
              <SegmentedControlItem key={opt.value} value={String(opt.value)}>
                {opt.label}
              </SegmentedControlItem>
            ))}
          </SegmentedControl>
        </div>

        <div className="flex items-center gap-2">
          <Select value={selectedTemplateId} onValueChange={setSelectedTemplateId}>
            <SelectTrigger className="w-[180px] text-[13px]">
              <SelectValue placeholder="Select template..." />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="none">Select template...</SelectItem>
              {activeTemplates.map((t) => (
                <SelectItem key={t.id} value={t.id}>
                  {t.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            size="sm"
            variant="highlight"
            disabled={selectedTemplateId === "none" || applyTemplate.isPending}
            onClick={handleApplyTemplate}
          >
            <Play className="size-3.5 mr-1" />
            Apply
          </Button>
        </div>
      </div>

      {isLoading ? (
        <Skeleton className="h-[300px]" />
      ) : (
        <WeekGrid
          weekStart={weekStart}
          assignments={assignments}
          crossCategoryConflicts={crossCategoryConflicts}
          shiftLabels={scheduleConfig?.shift_windows}
          onRemoveAssignment={handleRemoveAssignment}
          dayCount={dayCount}
          focusDay={focusDay}
        />
      )}

      {/* Template Manager */}
      <TemplateManagerDialog open={templatesOpen} onOpenChange={setTemplatesOpen} />

      {/* Quick Schedule */}
      <QuickScheduleDialog
        open={quickScheduleOpen}
        onOpenChange={setQuickScheduleOpen}
        weekStart={weekStart}
        assignments={assignments}
        crossCategoryConflicts={crossCategoryConflicts}
        roleFilter={quickScheduleRole}
        category={category}
      />
    </div>
  );
}
