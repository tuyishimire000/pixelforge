/**
 * Per-episode upload status badge.
 *
 * Renders a compact inline indicator showing the upload state for a
 * given episode: pending, uploading (with mini progress bar and speed),
 * completed, or failed (with attempt count).
 *
 * Used in episode history lists to give at-a-glance upload visibility.
 */

import { useUploadStore } from "@/stores/uploadStore";
import {
  Clock,
  Upload,
  Check,
  AlertTriangle,
} from "lucide-react";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatSpeed(bytesPerSecond: number): string {
  if (bytesPerSecond >= 1e9) return `${(bytesPerSecond / 1e9).toFixed(1)} GB/s`;
  if (bytesPerSecond >= 1e6) return `${(bytesPerSecond / 1e6).toFixed(1)} MB/s`;
  if (bytesPerSecond >= 1e3) return `${(bytesPerSecond / 1e3).toFixed(0)} KB/s`;
  return `${bytesPerSecond} B/s`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

interface UploadIndicatorProps {
  episodeId: string;
  className?: string;
}

export function UploadIndicator({ episodeId, className }: UploadIndicatorProps) {
  // Select only the matching queue item directly (avoids O(n) re-renders
  // when any other queue item changes — critical with 40+ episodes).
  const queueItem = useUploadStore(
    (s) => s.queue.find((i) => i.episode_id === episodeId),
  );
  const progress = useUploadStore((s) => s.activeProgress[episodeId]);

  if (!queueItem) {
    // No upload queued for this episode
    return null;
  }

  const { status, total_bytes, transferred_bytes, error_message } =
    queueItem;

  // Use live progress event data when available (more granular than SQLite poll)
  const liveTransferred = progress?.bytes_transferred ?? transferred_bytes;
  const liveTotal = progress?.total_bytes ?? total_bytes;
  const percent =
    liveTotal > 0 ? Math.round((liveTransferred / liveTotal) * 100) : 0;
  const speed = progress?.transfer_speed_bps ?? 0;

  return (
    <div
      className={cn(
        "inline-flex items-center gap-1.5 text-xs font-mono",
        className,
      )}
    >
      {status === "pending" && (
        <>
          <Clock className="size-3.5 text-muted-foreground" />
          <span className="text-muted-foreground">Queued</span>
        </>
      )}

      {status === "in_progress" && (
        <>
          <Upload className="size-3.5 text-blue-500 animate-pulse" />
          <div className="flex items-center gap-1.5">
            {/* Mini progress bar */}
            <div className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-blue-500 transition-all duration-300"
                style={{ width: `${Math.min(percent, 100)}%` }}
              />
            </div>
            <span className="text-blue-600 dark:text-blue-400 tabular-nums">
              {percent}%
            </span>
            {speed > 0 && (
              <span className="text-muted-foreground">
                {formatSpeed(speed)}
              </span>
            )}
          </div>
        </>
      )}

      {status === "completed" && (
        <>
          <Check className="size-3.5 text-emerald-500" />
          <span className="text-emerald-600 dark:text-emerald-400">
            Uploaded
          </span>
        </>
      )}

      {status === "failed" && (
        <>
          <AlertTriangle className="size-3.5 text-amber-500" />
          <span
            className="text-amber-600 dark:text-amber-400"
            title={error_message ?? "Upload failed"}
          >
            Failed
            {error_message && (
              <span className="text-muted-foreground font-normal">
                {" · "}
                {error_message.length > 60
                  ? error_message.slice(0, 60) + "…"
                  : error_message}
              </span>
            )}
          </span>
        </>
      )}
    </div>
  );
}
