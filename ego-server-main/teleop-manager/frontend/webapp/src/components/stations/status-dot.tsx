import { cn } from "@/lib/utils";
import type { StationStatus } from "@/lib/types";

const HEARTBEAT_STALE_MS = 15_000; // 15 seconds

interface StatusDotProps {
  status: StationStatus;
  lastHeartbeat: string | null;
  className?: string;
}

type ResolvedStatus = "active" | "recording" | "idle" | "error" | "offline";

function resolveStatus(
  status: StationStatus,
  lastHeartbeat: string | null
): ResolvedStatus {
  if (!lastHeartbeat) return "offline";

  const age = Date.now() - new Date(lastHeartbeat).getTime();
  if (age > HEARTBEAT_STALE_MS) return "offline";

  // Heartbeat is fresh -- use reported status
  if (status === "recording") return "recording";
  if (status === "active") return "active";
  if (status === "idle") return "idle";
  if (status === "error") return "error";

  return "offline";
}

const dotColors: Record<ResolvedStatus, string> = {
  recording: "bg-blue-500",
  active: "bg-emerald-500",
  idle: "bg-amber-400",
  error: "bg-red-500",
  offline: "bg-muted-foreground/40",
};

const labels: Record<ResolvedStatus, string> = {
  recording: "Recording",
  active: "Online",
  idle: "Idle",
  error: "Error",
  offline: "Offline",
};

export function StatusDot({ status, lastHeartbeat, className }: StatusDotProps) {
  const resolved = resolveStatus(status, lastHeartbeat);
  const pulsing = resolved === "recording";

  return (
    <span className={cn("inline-flex items-center gap-1.5", className)}>
      <span
        className={cn(
          "size-2.5 rounded-full shrink-0",
          dotColors[resolved],
          pulsing && "animate-pulse",
        )}
      />
      <span className="text-sm">{labels[resolved]}</span>
    </span>
  );
}

export { resolveStatus };
export type { ResolvedStatus };
