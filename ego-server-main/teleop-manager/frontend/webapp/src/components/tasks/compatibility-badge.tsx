import { AlertTriangle, CheckCircle2, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useTaskStationCompatibility } from "@/lib/api/tasks";

interface CompatibilityBadgeProps {
  taskId: string;
  stationId: string;
}

export function CompatibilityBadge({ taskId, stationId }: CompatibilityBadgeProps) {
  const { data: warnings, isLoading } = useTaskStationCompatibility(taskId, stationId);

  if (isLoading || !warnings) return null;

  if (warnings.length === 0) {
    return (
      <Badge variant="inline" className="text-green-600">
        <CheckCircle2 className="size-3" />
        Compatible
      </Badge>
    );
  }

  const hasCritical = warnings.some((w) => w.level === "critical");
  const hasWarning = warnings.some((w) => w.level === "warning");

  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge
            variant="inline"
            className={
              hasCritical
                ? "text-destructive"
                : hasWarning
                  ? "text-yellow-600"
                  : "text-muted-foreground"
            }
          >
            {hasCritical ? (
              <XCircle className="size-3" />
            ) : (
              <AlertTriangle className="size-3" />
            )}
            {warnings.length} {warnings.length === 1 ? "issue" : "issues"}
          </Badge>
        </TooltipTrigger>
        <TooltipContent side="bottom" className="max-w-xs">
          <ul className="text-xs space-y-1">
            {warnings.map((w, i) => (
              <li key={i} className="flex items-start gap-1.5">
                <span
                  className={
                    w.level === "critical"
                      ? "text-destructive"
                      : w.level === "warning"
                        ? "text-yellow-600"
                        : "text-muted-foreground"
                  }
                >
                  {w.level === "critical" ? "✕" : w.level === "warning" ? "⚠" : "ℹ"}
                </span>
                {w.message}
              </li>
            ))}
          </ul>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
