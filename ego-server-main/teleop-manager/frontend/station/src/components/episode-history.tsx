/**
 * Episode history list -- shows finalized episodes with duration,
 * frame count, upload status, and delete capability.
 *
 * Two modes:
 *   - "task": scoped to the current collection (shown in task recording view)
 *   - "global": all episodes across all tasks (shown in home view)
 *
 * Each row includes an inline UploadIndicator for real-time upload progress
 * and a delete button gated on both the live upload queue and upload_status.
 */

import { useEffect, useState, useCallback } from "react";
import { useTaskStore } from "@/stores/taskStore";
import { useUploadStore } from "@/stores/uploadStore";
import { useAuthStore } from "@/stores/authStore";
import { UploadIndicator } from "@/components/upload-indicator";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { commands } from "@/lib/tauri";
import type { EpisodeRecord } from "@/lib/tauri";
import {
  Trash2,
  ChevronDown,
  ChevronUp,
  Film,
  RotateCcw,
  AlertCircle,
  X,
} from "lucide-react";

// ---------------------------------------------------------------------------
// Duration formatter
// ---------------------------------------------------------------------------

function formatDuration(secs: number): string {
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

// ---------------------------------------------------------------------------
// Delete confirmation dialog
// ---------------------------------------------------------------------------

function DeleteConfirmation({
  onConfirm,
  onCancel,
}: {
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="flex items-center gap-2 text-xs">
      <span className="text-destructive font-medium">Delete?</span>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 px-2 text-xs text-destructive hover:text-destructive hover:bg-destructive/10"
        onClick={onConfirm}
      >
        Yes
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 px-2 text-xs"
        onClick={onCancel}
      >
        No
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

interface EpisodeHistoryProps {
  mode: "task" | "global";
  collectionId?: string;
}

/** Format station_id for display: "This station" or truncated ID. */
function stationLabel(
  stationId: string | null | undefined,
  myStationId: string | null,
): string | null {
  if (!stationId) return null;
  if (myStationId && stationId === myStationId) return "This station";
  return stationId.slice(0, 8) + "...";
}

export function EpisodeHistory({ mode, collectionId }: EpisodeHistoryProps) {
  const storeEpisodes = useTaskStore((s) =>
    mode === "task" ? s.episodes : s.globalEpisodes,
  );
  const loadEpisodes = useTaskStore((s) => s.loadEpisodes);
  const deleteEpisode = useTaskStore((s) => s.deleteEpisode);
  const uploadQueue = useUploadStore((s) => s.queue);
  const failedCount = useUploadStore((s) => s.queue.filter((i) => i.status === "failed").length);
  const retryAllFailed = useUploadStore((s) => s.retryAllFailed);
  const auth = useAuthStore((s) => s.auth);
  const myStationId = auth.status !== "unregistered" ? auth.station_id : null;

  const [isExpanded, setIsExpanded] = useState(true);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  // Remote-only episodes (from other stations, not in local SQLite)
  const [remoteEpisodes, setRemoteEpisodes] = useState<EpisodeRecord[]>([]);

  /** Check live upload queue to determine if an episode is currently uploading. */
  const isEpisodeUploading = useCallback(
    (episodeId: string) =>
      uploadQueue.some(
        (item) =>
          item.episode_id === episodeId &&
          (item.status === "in_progress" || item.status === "pending"),
      ),
    [uploadQueue],
  );

  // Load local episodes into the store (global mode, or task mode initial load)
  useEffect(() => {
    loadEpisodes(mode === "task" ? collectionId : undefined);
  }, [mode, collectionId, loadEpisodes]);

  // In task mode, fetch remote episodes from other stations as supplementary data.
  // Re-triggers when local episodes change (e.g. after recording) so the
  // remote-only set stays accurate.
  useEffect(() => {
    if (mode !== "task" || !collectionId) {
      setRemoteEpisodes([]);
      return;
    }
    let cancelled = false;
    commands
      .listCollectionEpisodes(collectionId)
      .then((all) => {
        if (cancelled) return;
        // Keep only episodes not already in local store
        const localIds = new Set(storeEpisodes.map((e) => e.id));
        setRemoteEpisodes(all.filter((e) => !localIds.has(e.id)));
      })
      .catch(() => {
        // Offline — no remote episodes available
        if (!cancelled) setRemoteEpisodes([]);
      });
    return () => { cancelled = true; };
  }, [mode, collectionId, storeEpisodes]);

  // Final episode list: local (reactive from store) + remote-only (supplementary)
  const episodes =
    mode === "task" && collectionId
      ? [...storeEpisodes, ...remoteEpisodes].sort(
          (a, b) => a.episode_index - b.episode_index,
        )
      : storeEpisodes;
  const episodeCount = episodes.length;

  // Empty state
  if (episodeCount === 0 && isExpanded) {
    return (
      <div className="rounded-lg border border-border bg-card/50 p-4">
        <div className="flex items-center gap-2 mb-3">
          <Film className="size-4 text-muted-foreground" />
          <h3 className="text-sm font-medium">Episode History</h3>
        </div>
        <p className="text-xs text-muted-foreground text-center py-3">
          {mode === "task"
            ? "No episodes recorded yet. Start recording to begin."
            : "No recording history. Select a task to begin."}
        </p>
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-border bg-card/50">
      {/* Header -- collapsible */}
      <button
        className="flex items-center justify-between w-full px-4 py-2.5 hover:bg-muted/30 transition-colors"
        onClick={() => setIsExpanded(!isExpanded)}
      >
        <div className="flex items-center gap-2">
          <Film className="size-4 text-muted-foreground" />
          <h3 className="text-sm font-medium">Episode History</h3>
          <Badge
            variant="inline"
            className="text-[10px] font-mono px-1.5 py-0"
          >
            {episodeCount}
          </Badge>
        </div>
        <div className="flex items-center gap-2">
          {failedCount > 0 && (
            <span
              role="button"
              className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-amber-600 dark:text-amber-400 hover:bg-accent hover:text-foreground transition-colors"
              onClick={(e) => {
                e.stopPropagation();
                retryAllFailed();
              }}
            >
              <RotateCcw className="size-3" />
              Retry {failedCount}
            </span>
          )}
          {isExpanded ? (
            <ChevronUp className="size-4 text-muted-foreground" />
          ) : (
            <ChevronDown className="size-4 text-muted-foreground" />
          )}
        </div>
      </button>

      {/* Episode list */}
      {isExpanded && (
        <div className="max-h-64 overflow-y-auto border-t border-border">
          {/* Delete error banner */}
          {deleteError && (
            <div className="flex items-center gap-2 px-3 py-2 text-xs text-destructive bg-destructive/10 border-b border-destructive/20">
              <AlertCircle className="size-3.5 shrink-0" />
              <span className="flex-1">Failed to delete episode: {deleteError}</span>
              <button
                type="button"
                className="p-0.5 rounded hover:bg-destructive/20 transition-colors"
                onClick={() => setDeleteError(null)}
              >
                <X className="size-3" />
              </button>
            </div>
          )}
          {episodes.map((episode, idx) => (
            <div
              key={episode.id}
              className="px-3 py-2 border-b border-border/50 last:border-b-0 hover:bg-muted/20 transition-colors"
            >
              {/* Row 1: Episode label + stats + delete */}
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <span className="text-xs font-mono font-medium text-foreground">
                    Ep {idx + 1}
                  </span>
                  {mode === "task" && episode.station_id && (
                    <Badge
                      variant="inline"
                      className={`text-[9px] px-1 py-0 font-normal ${
                        myStationId && episode.station_id === myStationId
                          ? "bg-primary/10 text-primary"
                          : "bg-muted text-muted-foreground"
                      }`}
                    >
                      {stationLabel(episode.station_id, myStationId)}
                    </Badge>
                  )}
                </div>
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span className="font-mono">
                    {formatDuration(episode.duration_secs)}
                  </span>
                  <span className="text-border">/</span>
                  <span className="font-mono">
                    {episode.frame_count.toLocaleString()}f
                  </span>
                  {/* Delete button */}
                  {deletingId === episode.id ? (
                    <DeleteConfirmation
                      onConfirm={async () => {
                        setDeletingId(null);
                        setDeleteError(null);
                        try {
                          await deleteEpisode(episode.id);
                        } catch (err) {
                          const msg =
                            err instanceof Error ? err.message : String(err);
                          setDeleteError(
                            msg || "Upload may be in progress",
                          );
                        }
                      }}
                      onCancel={() => setDeletingId(null)}
                    />
                  ) : (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-5 w-5 p-0 text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                      disabled={
                        isEpisodeUploading(episode.id) ||
                        episode.upload_status === "in_progress"
                      }
                      title={
                        isEpisodeUploading(episode.id) ||
                        episode.upload_status === "in_progress"
                          ? "Cannot delete during upload"
                          : "Delete episode"
                      }
                      onClick={() => setDeletingId(episode.id)}
                    >
                      <Trash2 className="size-3" />
                    </Button>
                  )}
                </div>
              </div>
              {/* Row 2: Upload status */}
              <div className="mt-1">
                <UploadIndicator episodeId={episode.id} />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
