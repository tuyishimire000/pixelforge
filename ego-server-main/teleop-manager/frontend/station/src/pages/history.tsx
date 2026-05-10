/**
 * History page — full episode browser with filters.
 *
 * Shows all local episodes in a list with collection name, duration,
 * frame count, upload status, and delete capability. Filterable by
 * collection and upload status.
 *
 * Phase 3 delivers filters + richer cards.
 * Thumbnails (get_episode_thumbnail Rust command) deferred to Phase 3.5.
 */

import { useEffect, useState, useMemo, useCallback, useRef } from "react";
import { useTaskStore } from "@/stores/taskStore";
import { useUploadStore } from "@/stores/uploadStore";
import { useAuthStore } from "@/stores/authStore";
import { UploadIndicator } from "@/components/upload-indicator";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { commands } from "@/lib/tauri";
import type { EpisodeRecord, CollectionResponse } from "@/lib/tauri";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Trash2,
  Film,
  Clock,
  Layers,
  Filter,
  ArrowUpDown,
} from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";

// ---------------------------------------------------------------------------
// Duration formatter
// ---------------------------------------------------------------------------

function formatDuration(secs: number): string {
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

function formatTimestamp(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// ---------------------------------------------------------------------------
// Filter bar
// ---------------------------------------------------------------------------

interface Filters {
  collectionId: string | null;
  uploadStatus: string | null;
  stationFilter: string | null; // "mine" | "other" | null (all)
  sortNewest: boolean;
}

function FilterBar({
  filters,
  setFilters,
  collections,
  hasStationData,
}: {
  filters: Filters;
  setFilters: (f: Filters) => void;
  collections: CollectionResponse[];
  hasStationData: boolean;
}) {
  return (
    <div className="flex items-center gap-3 flex-wrap">
      {/* Collection filter */}
      <div className="flex items-center gap-1.5">
        <Filter className="size-3.5 text-muted-foreground" />
        <Select
          value={filters.collectionId ?? "all"}
          onValueChange={(v) =>
            setFilters({ ...filters, collectionId: v === "all" ? null : v })
          }
        >
          <SelectTrigger size="sm" className="h-8 text-xs min-w-[140px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All collections</SelectItem>
            {collections.map((c) => (
              <SelectItem key={c.id} value={c.id} className="text-xs">
                {c.name ?? c.dataset_name ?? c.id.slice(0, 8)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Upload status filter */}
      <Select
        value={filters.uploadStatus ?? "all"}
        onValueChange={(v) =>
          setFilters({ ...filters, uploadStatus: v === "all" ? null : v })
        }
      >
        <SelectTrigger size="sm" className="h-8 text-xs min-w-[120px]">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all" className="text-xs">All statuses</SelectItem>
          <SelectItem value="pending" className="text-xs">Pending</SelectItem>
          <SelectItem value="in_progress" className="text-xs">Uploading</SelectItem>
          <SelectItem value="completed" className="text-xs">Uploaded</SelectItem>
          <SelectItem value="failed" className="text-xs">Failed</SelectItem>
        </SelectContent>
      </Select>

      {/* Station filter (only when episodes have station data) */}
      {hasStationData && (
        <Select
          value={filters.stationFilter ?? "all"}
          onValueChange={(v) =>
            setFilters({ ...filters, stationFilter: v === "all" ? null : v })
          }
        >
          <SelectTrigger size="sm" className="h-8 text-xs min-w-[120px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All stations</SelectItem>
            <SelectItem value="mine" className="text-xs">This station</SelectItem>
            <SelectItem value="other" className="text-xs">Other stations</SelectItem>
          </SelectContent>
        </Select>
      )}

      {/* Sort toggle */}
      <button
        type="button"
        onClick={() => setFilters({ ...filters, sortNewest: !filters.sortNewest })}
        className="flex items-center gap-1 h-8 rounded-md border border-border bg-card px-2 text-xs text-muted-foreground hover:text-foreground transition-colors"
      >
        <ArrowUpDown className="size-3" />
        {filters.sortNewest ? "Newest first" : "Oldest first"}
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Episode row
// ---------------------------------------------------------------------------

function EpisodeThumbnail({ datasetPath, episodeIndex }: { datasetPath: string; episodeIndex: number }) {
  const [src, setSrc] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [visible, setVisible] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // Only start loading when the element scrolls into view
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "200px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    commands
      .getEpisodeThumbnail(datasetPath, episodeIndex)
      .then((result) => {
        if (!cancelled) {
          setSrc(result);
          setLoaded(true);
        }
      })
      .catch(() => {
        if (!cancelled) setLoaded(true);
      });
    return () => { cancelled = true; };
  }, [visible, datasetPath, episodeIndex]);

  if (!loaded) {
    return <div ref={ref} className="w-16 h-10 rounded bg-muted animate-pulse shrink-0" />;
  }

  if (!src) {
    return (
      <div className="w-16 h-10 rounded bg-muted flex items-center justify-center shrink-0">
        <Film className="size-4 text-muted-foreground/30" />
      </div>
    );
  }

  return (
    <img
      src={src}
      alt={`Episode ${episodeIndex + 1}`}
      className="w-16 h-10 rounded object-cover shrink-0"
    />
  );
}

function EpisodeRow({
  episode,
  collectionName,
  onDelete,
  isUploading,
  myStationId,
}: {
  episode: EpisodeRecord;
  collectionName: string;
  onDelete: (id: string) => void;
  isUploading: boolean;
  myStationId: string | null;
}) {
  const [confirmDelete, setConfirmDelete] = useState(false);
  const deleteDisabled = isUploading || episode.upload_status === "in_progress";
  const isMyStation = myStationId != null && episode.station_id === myStationId;
  const stationDisplay = episode.station_id
    ? isMyStation
      ? "This station"
      : episode.station_id.slice(0, 8) + "..."
    : null;

  return (
    <div className="flex items-center gap-4 px-4 py-3 border-b border-border/50 last:border-b-0 hover:bg-muted/20 transition-colors">
      {/* Thumbnail */}
      <EpisodeThumbnail
        datasetPath={episode.dataset_path}
        episodeIndex={episode.episode_index}
      />

      {/* Episode info */}
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-sm font-mono font-medium">
            Ep {episode.episode_index + 1}
          </span>
          <span className="text-xs text-muted-foreground truncate">
            {collectionName}
          </span>
          {stationDisplay && (
            <Badge
              variant="inline"
              className={`text-[9px] px-1 py-0 font-normal ${
                isMyStation
                  ? "bg-primary/10 text-primary"
                  : "bg-muted text-muted-foreground"
              }`}
            >
              {stationDisplay}
            </Badge>
          )}
        </div>
        <div className="flex items-center gap-3 mt-0.5 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <Clock className="size-3" />
            {formatDuration(episode.duration_secs)}
          </span>
          <span className="flex items-center gap-1">
            <Layers className="size-3" />
            {episode.frame_count.toLocaleString()}f
          </span>
          <span>{formatTimestamp(episode.created_at)}</span>
        </div>
      </div>

      {/* Upload status */}
      <div className="w-32 shrink-0">
        <UploadIndicator episodeId={episode.id} />
      </div>

      {/* Delete */}
      <div className="w-20 shrink-0 flex justify-end">
        {confirmDelete ? (
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-xs text-destructive hover:text-destructive hover:bg-destructive/10"
              onClick={() => {
                onDelete(episode.id);
                setConfirmDelete(false);
              }}
            >
              Yes
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-xs"
              onClick={() => setConfirmDelete(false)}
            >
              No
            </Button>
          </div>
        ) : (
          <Button
            variant="ghost"
            size="sm"
            className="h-6 w-6 p-0 text-muted-foreground hover:text-destructive hover:bg-destructive/10"
            disabled={deleteDisabled}
            onClick={() => setConfirmDelete(true)}
          >
            <Trash2 className="size-3.5" />
          </Button>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Summary stats
// ---------------------------------------------------------------------------

function HistoryStats({ episodes }: { episodes: EpisodeRecord[] }) {
  const totalDuration = episodes.reduce((s, e) => s + e.duration_secs, 0);
  const totalFrames = episodes.reduce((s, e) => s + e.frame_count, 0);

  return (
    <div className="flex items-center gap-6 text-xs text-muted-foreground">
      <span className="flex items-center gap-1.5">
        <Film className="size-3.5" />
        {episodes.length} episode{episodes.length !== 1 ? "s" : ""}
      </span>
      <span className="flex items-center gap-1.5">
        <Clock className="size-3.5" />
        {formatDuration(totalDuration)} total
      </span>
      <span className="flex items-center gap-1.5">
        <Layers className="size-3.5" />
        {totalFrames.toLocaleString()} frames
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export function HistoryPage() {
  const collections = useTaskStore((s) => s.collections);
  const fetchCollections = useTaskStore((s) => s.fetchCollections);
  const deleteEpisode = useTaskStore((s) => s.deleteEpisode);
  const uploadQueue = useUploadStore((s) => s.queue);
  const auth = useAuthStore((s) => s.auth);
  const myStationId = auth.status !== "unregistered" ? auth.station_id : null;

  const [localEpisodes, setLocalEpisodes] = useState<EpisodeRecord[]>([]);
  const [remoteEpisodes, setRemoteEpisodes] = useState<EpisodeRecord[]>([]);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>({
    collectionId: null,
    uploadStatus: null,
    stationFilter: null,
    sortNewest: true,
  });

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

  useEffect(() => {
    fetchCollections();
  }, [fetchCollections]);

  // Poll local episodes for real-time upload status updates
  const loadLocal = useCallback(() => {
    commands.listLocalEpisodes().then(setLocalEpisodes).catch(() => {});
  }, []);

  useEffect(() => {
    loadLocal();
    const interval = setInterval(loadLocal, 10_000);
    return () => clearInterval(interval);
  }, [loadLocal]);

  // Fetch remote-only episodes (from other stations) via merged view.
  // Re-triggers when local episode count changes to keep the sets in sync,
  // but uses count instead of the array reference to avoid re-fetching on
  // every poll cycle when nothing actually changed.
  const localEpisodeCount = localEpisodes.length;
  const localEpisodesRef = useRef(localEpisodes);
  localEpisodesRef.current = localEpisodes;

  useEffect(() => {
    let cancelled = false;
    commands
      .listCollectionEpisodes()
      .then((all) => {
        if (cancelled) return;
        const localIds = new Set(localEpisodesRef.current.map((e) => e.id));
        setRemoteEpisodes(all.filter((e) => !localIds.has(e.id)));
      })
      .catch(() => {
        if (!cancelled) setRemoteEpisodes([]);
      });
    return () => { cancelled = true; };
  }, [localEpisodeCount]);

  // Merge: local (reactive, has upload status) + remote-only (supplementary)
  const allEpisodes = useMemo(() => {
    const merged = [...localEpisodes, ...remoteEpisodes];
    // Deduplicate by id (shouldn't happen but defensive)
    const seen = new Set<string>();
    return merged.filter((e) => {
      if (seen.has(e.id)) return false;
      seen.add(e.id);
      return true;
    });
  }, [localEpisodes, remoteEpisodes]);

  // Build collection name lookup
  const collectionNames = useMemo(() => {
    const map: Record<string, string> = {};
    for (const c of collections) {
      map[c.id] = c.name ?? c.dataset_name ?? c.id.slice(0, 8);
    }
    return map;
  }, [collections]);

  // Check if any episodes have station_id data
  const hasStationData = useMemo(
    () => allEpisodes.some((e) => e.station_id != null),
    [allEpisodes],
  );

  // Apply filters
  const filtered = useMemo(() => {
    let result = [...allEpisodes];
    if (filters.collectionId) {
      result = result.filter((e) => e.collection_id === filters.collectionId);
    }
    if (filters.uploadStatus) {
      result = result.filter((e) => e.upload_status === filters.uploadStatus);
    }
    if (filters.stationFilter === "mine") {
      result = result.filter((e) => e.station_id === myStationId);
    } else if (filters.stationFilter === "other") {
      result = result.filter((e) => e.station_id != null && e.station_id !== myStationId);
    }
    result.sort((a, b) => {
      const ta = new Date(a.created_at).getTime();
      const tb = new Date(b.created_at).getTime();
      return filters.sortNewest ? tb - ta : ta - tb;
    });
    return result;
  }, [allEpisodes, filters, myStationId]);

  const handleDelete = useCallback(
    (id: string) => {
      setDeleteError(null);
      deleteEpisode(id)
        .then(() => {
          // Optimistically remove from both local and remote state
          setLocalEpisodes((prev) => prev.filter((e) => e.id !== id));
          setRemoteEpisodes((prev) => prev.filter((e) => e.id !== id));
        })
        .catch((err) => {
          const msg = err instanceof Error ? err.message : String(err);
          setDeleteError(msg || "Upload may be in progress");
        });
    },
    [deleteEpisode],
  );

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="font-serif text-lg font-medium tracking-tight">
          Episode History
        </h2>
        <HistoryStats episodes={filtered} />
      </div>

      <FilterBar
        filters={filters}
        setFilters={setFilters}
        collections={collections}
        hasStationData={hasStationData}
      />

      {/* Delete error banner */}
      {deleteError && (
        <Alert variant="error" dismissible onDismiss={() => setDeleteError(null)}>
          <AlertDescription>Failed to delete episode: {deleteError}</AlertDescription>
        </Alert>
      )}

      {filtered.length === 0 ? (
        <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-12 text-center">
          <Film className="size-10 text-muted-foreground/30 mx-auto mb-3" />
          <p className="text-muted-foreground">No episodes found</p>
          <p className="text-muted-foreground/70 mt-1 text-sm">
            {allEpisodes.length > 0
              ? "Try adjusting your filters."
              : "Record some episodes to see them here."}
          </p>
        </div>
      ) : (
        <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border overflow-hidden">
          {filtered.map((episode) => (
            <EpisodeRow
              key={episode.id}
              episode={episode}
              collectionName={collectionNames[episode.collection_id] ?? "Unknown"}
              onDelete={handleDelete}
              isUploading={isEpisodeUploading(episode.id)}
              myStationId={myStationId}
            />
          ))}
        </div>
      )}
    </div>
  );
}
