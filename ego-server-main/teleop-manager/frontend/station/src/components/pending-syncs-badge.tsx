/**
 * Pending syncs badge -- shows "N pending syncs" when there are offline
 * API calls queued for replay.
 *
 * - Hidden when count is 0
 * - Subtle amber badge, not alarming
 * - Uses uploadStore.pendingSyncCount for the value
 */

import { useUploadStore } from "@/stores/uploadStore";
import { RefreshCw } from "lucide-react";

export function PendingSyncsBadge() {
  const pendingSyncCount = useUploadStore((s) => s.pendingSyncCount);

  // Hidden when nothing is pending
  if (pendingSyncCount === 0) {
    return null;
  }

  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-600 dark:text-amber-400">
      <RefreshCw className="h-3 w-3" />
      {pendingSyncCount} pending
    </span>
  );
}
