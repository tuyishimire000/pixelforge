/**
 * Control mode badge -- persistent indicator in the station header.
 *
 * Shows "TELEOP" (blue) or "POLICY" (amber) with a brief 2s pulse
 * animation on mode transitions. Tooltip shows model status hint.
 *
 * Reads controlMode and modelLoaded from doraStore (updated at ~5Hz).
 */

import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { useDoraStore } from "@/stores/doraStore";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

export function ControlModeBadge() {
  const controlMode = useDoraStore((s) => s.controlMode);
  const modelLoaded = useDoraStore((s) => s.modelLoaded);
  const [flash, setFlash] = useState(false);
  const prevMode = useRef(controlMode);

  // Flash on mode change
  useEffect(() => {
    if (controlMode !== prevMode.current) {
      prevMode.current = controlMode;
      setFlash(true);
      const timer = setTimeout(() => setFlash(false), 2000);
      return () => clearTimeout(timer);
    }
  }, [controlMode]);

  const isTeleop = controlMode === "teleop";

  const badge = (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2.5 py-0.5 text-xs font-semibold tracking-wider uppercase transition-colors border",
        isTeleop
          ? "bg-blue-500/15 text-blue-400 border-blue-500/25"
          : "bg-amber-500/15 text-amber-400 border-amber-500/25",
        flash && "animate-pulse"
      )}
    >
      {controlMode}
    </span>
  );

  return (
    <Tooltip>
      <TooltipTrigger asChild>{badge}</TooltipTrigger>
      <TooltipContent side="bottom">
        <p>
          {isTeleop
            ? "Leader arm controls the follower"
            : "VLA policy controls the follower"}
        </p>
        {!modelLoaded && (
          <p className="text-muted-foreground text-xs mt-1">
            No model loaded -- Ctrl+M to toggle when available
          </p>
        )}
      </TooltipContent>
    </Tooltip>
  );
}
