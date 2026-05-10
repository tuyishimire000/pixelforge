import { Link } from "react-router-dom";
import { ArrowLeft, Clock } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { SHIFT_LABELS } from "@/lib/types";
import type { ShiftType } from "@/lib/types";

interface ShiftDetailHeaderProps {
  date: string;
  shiftType: ShiftType;
}

const FULL_DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const FULL_MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

export function ShiftDetailHeader({ date, shiftType }: ShiftDetailHeaderProps) {
  const d = new Date(date + "T00:00:00");
  const dayName = FULL_DAY_NAMES[d.getDay()];
  const monthName = FULL_MONTH_NAMES[d.getMonth()];
  const dayNum = d.getDate();

  const shortDate = d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
  const shiftInfo = SHIFT_LABELS[shiftType];

  return (
    <div>
      <div className="flex items-center gap-2 text-[12px] text-muted-foreground mb-2">
        <Link
          to="/schedules"
          className="flex items-center gap-1 hover:text-foreground transition-colors"
        >
          <ArrowLeft className="size-3.5" />
          Schedules
        </Link>
        <span>/</span>
        <span>{shortDate}</span>
        <span>/</span>
        <span>{shiftInfo.label}</span>
      </div>
      <div className="flex items-center gap-3">
        <h1 className="font-serif text-[28px]">
          {dayName} {monthName} {dayNum} — {shiftInfo.label}
        </h1>
        <Badge variant="chip" className="text-[11px] gap-1">
          <Clock className="size-3" />
          {shiftInfo.time}
        </Badge>
      </div>
    </div>
  );
}
