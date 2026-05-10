import { cn } from "@/lib/utils";

const PRIORITY_CONFIG: Record<number, { label: string; color: string }> = {
  0: { label: "No priority", color: "text-muted-foreground/50" },
  1: { label: "Low", color: "text-muted-foreground" },
  2: { label: "Medium", color: "text-yellow-500" },
  3: { label: "High", color: "text-orange-500" },
  4: { label: "Urgent", color: "text-red-500" },
};

function PriorityIcon({ priority, className }: { priority: number; className?: string }) {
  const bars = Math.min(Math.max(priority, 0), 4);
  if (bars === 0) {
    return (
      <svg width="14" height="14" viewBox="0 0 16 16" className={cn("text-muted-foreground/40", className)}>
        <line x1="1" y1="8" x2="5" y2="8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
        <line x1="7" y1="8" x2="11" y2="8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" className={className}>
      {[0, 1, 2, 3].map((i) => (
        <rect
          key={i}
          x={1 + i * 4}
          y={12 - (i + 1) * 3}
          width="3"
          height={(i + 1) * 3}
          rx="0.5"
          fill="currentColor"
          opacity={i < bars ? 1 : 0.15}
        />
      ))}
    </svg>
  );
}

interface PriorityBadgeProps {
  priority: number;
  showLabel?: boolean;
}

export function PriorityBadge({ priority, showLabel = true }: PriorityBadgeProps) {
  const config = PRIORITY_CONFIG[priority] ?? PRIORITY_CONFIG[0];
  return (
    <span className={cn("inline-flex items-center gap-1.5", config.color)}>
      <PriorityIcon priority={priority} />
      {showLabel && <span className="text-xs">{config.label}</span>}
    </span>
  );
}
