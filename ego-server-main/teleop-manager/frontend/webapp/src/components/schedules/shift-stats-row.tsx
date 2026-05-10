import { ClipboardList, Users, Target, Timer } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import type { ShiftPlan, ShiftAssignment } from "@/lib/types";

interface ShiftStatsRowProps {
  plans: ShiftPlan[];
  assignments: ShiftAssignment[];
}

function formatHours(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  if (h === 0) return `${m}m`;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

export function ShiftStatsRow({ plans, assignments }: ShiftStatsRowProps) {
  const uniqueOperators = new Set<string>();
  assignments.forEach((a) => uniqueOperators.add(a.operator_id));
  plans.forEach((p) => p.operators.forEach((o) => uniqueOperators.add(o.operator_id)));

  const totalTarget = plans.reduce((sum, p) => sum + p.target_episodes, 0);
  const totalCompleted = plans.reduce((sum, p) => sum + p.completed_episodes, 0);
  const totalDuration = plans.reduce((sum, p) => sum + p.total_duration_secs, 0);

  const stats = [
    { label: "Planned Tasks", value: plans.length, icon: ClipboardList },
    { label: "Operators", value: uniqueOperators.size, icon: Users },
    {
      label: "Episodes",
      value: totalTarget > 0 ? `${totalCompleted} / ${totalTarget}` : `${totalCompleted}`,
      icon: Target,
    },
    { label: "Recording Time", value: formatHours(totalDuration), icon: Timer },
  ];

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
      {stats.map((s) => (
        <Card key={s.label}>
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-muted-foreground mb-1">
              <s.icon className="size-3.5" />
              <span className="text-[11px] font-medium">{s.label}</span>
            </div>
            <div className="text-xl font-semibold">{s.value}</div>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
