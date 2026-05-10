/**
 * Global upload summary panel for the controls sidebar.
 *
 * Shows upload queue depth, currently uploading file with progress bar
 * and transfer speed, total progress, failed count, and pending sync
 * count badge. Compact card design fitting in the 72-width sidebar.
 */

import { useMemo } from "react";
import { useUploadStore } from "@/stores/uploadStore";
import { Upload, CloudOff, RefreshCw, ArrowUpDown, RotateCcw, Trash2 } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatBytes(bytes: number): string {
  if (bytes >= 1e12) return `${(bytes / 1e12).toFixed(1)} TB`;
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  if (bytes >= 1e3) return `${(bytes / 1e3).toFixed(0)} KB`;
  return `${bytes} B`;
}

function formatSpeed(bytesPerSecond: number): string {
  if (bytesPerSecond >= 1e9) return `${(bytesPerSecond / 1e9).toFixed(1)} GB/s`;
  if (bytesPerSecond >= 1e6) return `${(bytesPerSecond / 1e6).toFixed(1)} MB/s`;
  if (bytesPerSecond >= 1e3) return `${(bytesPerSecond / 1e3).toFixed(0)} KB/s`;
  return `${bytesPerSecond} B/s`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function UploadSummary() {
  // Select raw store references (stable between state changes)
  const queue = useUploadStore((s) => s.queue);
  const pendingSyncCount = useUploadStore((s) => s.pendingSyncCount);
  const activeProgress = useUploadStore((s) => s.activeProgress);
  const retryAllFailed = useUploadStore((s) => s.retryAllFailed);
  const recentDeletions = useUploadStore((s) => s.recentDeletions);
  const recentErrors = useUploadStore((s) => s.recentErrors);

  // Derive from raw state in component (re-compute only when queue changes)
  const uploading = useMemo(() => queue.filter((i) => i.status === "in_progress"), [queue]);
  const pending = useMemo(() => queue.filter((i) => i.status === "pending"), [queue]);
  const failed = useMemo(() => queue.filter((i) => i.status === "failed"), [queue]);
  const totalBytes = useMemo(() => queue.reduce((sum, i) => sum + i.total_bytes, 0), [queue]);
  const transferred = useMemo(() => queue.reduce((sum, i) => sum + i.transferred_bytes, 0), [queue]);
  const queueDepth = uploading.length + pending.length;

  // Find the currently uploading episode's live progress
  const activeUpload = uploading[0];
  const liveProgress = activeUpload
    ? activeProgress[activeUpload.episode_id]
    : null;

  // Overall progress percentage
  const overallPercent =
    totalBytes > 0 ? Math.round((transferred / totalBytes) * 100) : 0;

  // If nothing is queued and no sync pending, show minimal state
  const isEmpty = queueDepth === 0 && failed.length === 0 && pendingSyncCount === 0 && recentDeletions.length === 0 && recentErrors.length === 0;

  return (
    <div className="backdrop-blur-sm bg-card rounded-lg border border-border p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Upload className="size-4 text-muted-foreground" />
          <span className="text-sm font-medium">Uploads</span>
        </div>
        {queueDepth > 0 && (
          <span className="text-xs font-mono text-muted-foreground tabular-nums">
            {queueDepth} queued
          </span>
        )}
      </div>

      {isEmpty ? (
        <p className="text-xs text-muted-foreground">No uploads in progress</p>
      ) : (
        <>
          {/* Currently uploading */}
          {activeUpload && (
            <div className="space-y-1.5">
              <div className="flex items-center gap-1.5">
                <Upload className="size-3 text-blue-500 animate-pulse" />
                <span className="text-xs text-foreground truncate max-w-[200px]">
                  {liveProgress?.file_name ?? "Uploading..."}
                </span>
              </div>

              {/* Progress bar */}
              <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full rounded-full bg-blue-500 transition-all duration-300"
                  style={{
                    width: `${Math.min(
                      liveProgress
                        ? Math.round(
                            (liveProgress.bytes_transferred /
                              Math.max(liveProgress.total_bytes, 1)) *
                              100,
                          )
                        : Math.round(
                            (activeUpload.transferred_bytes /
                              Math.max(activeUpload.total_bytes, 1)) *
                              100,
                          ),
                      100,
                    )}%`,
                  }}
                />
              </div>

              {/* Speed and file progress */}
              <div className="flex items-center justify-between text-[11px] font-mono text-muted-foreground">
                {liveProgress && (
                  <>
                    <span className="tabular-nums">
                      {liveProgress.files_completed}/{liveProgress.total_files} files
                    </span>
                    {liveProgress.transfer_speed_bps > 0 && (
                      <span className="tabular-nums">
                        {formatSpeed(liveProgress.transfer_speed_bps)}
                      </span>
                    )}
                  </>
                )}
              </div>
            </div>
          )}

          {/* Total progress (when multiple items queued) */}
          {queueDepth > 1 && totalBytes > 0 && (
            <div className="text-xs font-mono text-foreground">
              {formatBytes(transferred)} / {formatBytes(totalBytes)}{" "}
              <span className="text-muted-foreground">({overallPercent}%)</span>
            </div>
          )}

          {/* Pending count */}
          {pending.length > 0 && !activeUpload && (
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <RefreshCw className="size-3" />
              <span>
                {pending.length} episode{pending.length !== 1 ? "s" : ""} waiting
              </span>
            </div>
          )}

          {/* Real-time upload error banner */}
          {recentErrors.length > 0 && (
            <Alert variant="error">
              <AlertDescription className="space-y-1">
                {recentErrors.map(({ event: err }, i) => (
                  <p key={`err-${err.episode_id}-${i}`} className="break-all whitespace-pre-wrap">
                    Ep {err.episode_index}: {err.error_message}
                  </p>
                ))}
              </AlertDescription>
            </Alert>
          )}

          {/* Failed uploads */}
          {failed.length > 0 && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-xs text-amber-600 dark:text-amber-400">
                  <CloudOff className="size-3" />
                  <span>
                    {failed.length} failed upload{failed.length !== 1 ? "s" : ""}
                  </span>
                </div>
                <button
                  onClick={() => retryAllFailed()}
                  className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
                >
                  <RotateCcw className="size-3" />
                  Retry All
                </button>
              </div>
              {/* Per-item error list (scrollable) */}
              <div className="max-h-[8rem] overflow-y-auto space-y-0.5">
                {failed.map((item) => (
                  <div
                    key={item.id}
                    className="text-[11px] text-muted-foreground break-all whitespace-pre-wrap"
                  >
                    <span className="font-mono">Ep {item.episode_index}</span>
                    {": "}
                    <span className="text-amber-600 dark:text-amber-400">
                      {item.error_message ?? "Unknown error"}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Recent S3 deletions */}
          {recentDeletions.length > 0 && (
            <div className="space-y-0.5">
              {recentDeletions.map(({ event: d }, i) => (
                <div
                  key={`del-${d.s3_prefix}-${d.episode_index}-${i}`}
                  className="flex items-center gap-1.5 text-[11px]"
                >
                  <Trash2 className={`size-3 ${d.status === "completed" ? "text-emerald-500" : "text-amber-500"}`} />
                  <span className={d.status === "completed" ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600 dark:text-amber-400"}>
                    {d.status === "completed"
                      ? `Cleaned ${d.objects_deleted} S3 object${d.objects_deleted !== 1 ? "s" : ""} for ep ${d.episode_index}`
                      : `S3 cleanup failed for ep ${d.episode_index}`}
                  </span>
                </div>
              ))}
            </div>
          )}

          {/* Pending syncs badge */}
          {pendingSyncCount > 0 && (
            <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <ArrowUpDown className="size-3" />
              <span>
                {pendingSyncCount} pending sync{pendingSyncCount !== 1 ? "s" : ""}
              </span>
            </div>
          )}
        </>
      )}
    </div>
  );
}
