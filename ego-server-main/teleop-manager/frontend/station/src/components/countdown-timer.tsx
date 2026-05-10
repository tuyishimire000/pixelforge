/**
 * Inline countdown timer for the rubric panel.
 *
 * Purely presentational -- the tick logic lives in trialStore.tickTimer().
 * This component just renders the current remainingSecs value with
 * color progression: green (>50%) -> yellow (>20%) -> red (<=20%).
 *
 * When remainingSecs or totalSecs is null, returns null (no timer shown
 * when no timeout is configured).
 */

import { cn } from "@/lib/utils";

interface CountdownTimerProps {
  remainingSecs: number | null;
  totalSecs: number | null;
}

export function CountdownTimer({
  remainingSecs,
  totalSecs,
}: CountdownTimerProps) {
  if (remainingSecs === null || totalSecs === null) return null;

  const ceilSecs = Math.ceil(remainingSecs);
  const minutes = Math.floor(ceilSecs / 60);
  const seconds = ceilSecs % 60;
  const display = `${minutes}:${String(seconds).padStart(2, "0")}`;

  const ratio = totalSecs > 0 ? remainingSecs / totalSecs : 1;

  // Color progression based on remaining ratio
  let timeColor: string;
  if (ratio > 0.5) {
    timeColor = "text-emerald-500";
  } else if (ratio > 0.2) {
    timeColor = "text-yellow-500";
  } else {
    timeColor = "text-destructive";
  }

  const isUrgent = ratio <= 0.2;

  return (
    <div
      className={cn(
        "rounded-lg border border-border bg-card/60 px-4 py-2 text-center",
        isUrgent && "animate-pulse border-destructive",
      )}
    >
      <span className={cn("font-mono text-2xl font-bold tabular-nums", timeColor)}>
        {display}
      </span>
    </div>
  );
}
