// Auto-save status indicator: shows Saved/Saving/Error status.
// Small and unobtrusive, placed in the editor header area.

import { Check, Loader2, AlertCircle } from "lucide-react";
import type { SaveStatus } from "@/hooks/use-auto-save";

export interface SaveIndicatorProps {
  status: SaveStatus;
}

export function SaveIndicator({ status }: SaveIndicatorProps) {
  if (status === "idle") return null;

  return (
    <div className="flex items-center gap-1.5 transition-opacity duration-200">
      {status === "saved" && (
        <>
          <Check className="size-3.5 text-success" />
          <span className="text-[11px] text-success">Saved</span>
        </>
      )}
      {status === "saving" && (
        <>
          <Loader2 className="size-3.5 text-muted-foreground animate-spin" />
          <span className="text-[11px] text-muted-foreground">Saving...</span>
        </>
      )}
      {status === "error" && (
        <>
          <AlertCircle className="size-3.5 text-destructive" />
          <span className="text-[11px] text-destructive">Error saving</span>
        </>
      )}
    </div>
  );
}
