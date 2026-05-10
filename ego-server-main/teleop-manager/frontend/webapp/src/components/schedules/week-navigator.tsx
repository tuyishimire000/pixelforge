import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";

interface WeekNavigatorProps {
  weekStart: Date;
  onWeekChange: (newStart: Date) => void;
}

function formatDateRange(start: Date): string {
  const end = new Date(start);
  end.setDate(end.getDate() + 6);
  const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };
  return `${start.toLocaleDateString(undefined, opts)} - ${end.toLocaleDateString(undefined, opts, )}`;
}

export function WeekNavigator({ weekStart, onWeekChange }: WeekNavigatorProps) {
  function shiftWeek(delta: number) {
    const d = new Date(weekStart);
    d.setDate(d.getDate() + delta * 7);
    onWeekChange(d);
  }

  function goToday() {
    const today = new Date();
    const day = today.getDay();
    const diff = day === 0 ? -6 : 1 - day;
    const monday = new Date(today);
    monday.setDate(today.getDate() + diff);
    monday.setHours(0, 0, 0, 0);
    onWeekChange(monday);
  }

  return (
    <div className="flex items-center gap-2">
      <Button variant="outline" size="icon" className="size-8" onClick={() => shiftWeek(-1)}>
        <ChevronLeft className="size-4" />
      </Button>
      <Button variant="outline" size="sm" onClick={goToday}>
        Today
      </Button>
      <Button variant="outline" size="icon" className="size-8" onClick={() => shiftWeek(1)}>
        <ChevronRight className="size-4" />
      </Button>
      <span className="text-sm font-medium ml-2">{formatDateRange(weekStart)}</span>
    </div>
  );
}
