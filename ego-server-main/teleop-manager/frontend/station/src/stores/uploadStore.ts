/**
 * Zustand store for upload queue state and progress tracking.
 *
 * Fetches upload queue from Rust SQLite, listens to "upload:progress"
 * Tauri events for real-time transfer updates, and exposes derived
 * selectors for UI components (queue depth, active uploads, totals).
 *
 * Polling interval: 10 seconds (background refresh of queue state
 * from SQLite, picking up status changes from the S3 pusher task).
 */

import { create } from "zustand";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  UploadQueueItem,
  UploadProgressEvent,
  UploadErrorEvent,
  DeletionEvent,
} from "@/lib/tauri";

/** DeletionEvent with a timestamp for time-based expiry. */
interface TimestampedDeletion { event: DeletionEvent; addedAt: number; }
/** UploadErrorEvent with a timestamp for time-based expiry. */
interface TimestampedError { event: UploadErrorEvent; addedAt: number; }
import { commands, EVENTS } from "@/lib/tauri";
import { errorMessage } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Store interface
// ---------------------------------------------------------------------------

interface UploadStore {
  queue: UploadQueueItem[];
  activeProgress: Record<string, UploadProgressEvent>; // keyed by episode_id
  pendingSyncCount: number;
  /** Recent S3 deletion events (completed/failed), auto-cleared after 15s. */
  recentDeletions: TimestampedDeletion[];
  /** Recent upload error events from the S3 pusher, auto-cleared after 30s. */
  recentErrors: TimestampedError[];
  isLoading: boolean;
  error: string | null;

  // Actions
  initialize: () => Promise<void>;
  dispose: () => void;
  refreshQueue: () => Promise<void>;
  queueUpload: (params: {
    episodeId: string;
    collectionId: string;
    datasetRoot: string;
    datasetPath: string;
    episodeIndex: number;
    s3Bucket: string;
  }) => Promise<void>;
  cancelUpload: (uploadId: string) => Promise<void>;
  retryAllFailed: () => Promise<void>;
  refreshSyncCount: () => Promise<void>;
}

// ---------------------------------------------------------------------------
// Module-level cleanup handles (not stored in Zustand to avoid re-renders)
// ---------------------------------------------------------------------------

let _unlistenFn: UnlistenFn | null = null;
let _unlistenDeletionFn: UnlistenFn | null = null;
let _unlistenErrorFn: UnlistenFn | null = null;
let _pollInterval: ReturnType<typeof setInterval> | null = null;
let _sweepInterval: ReturnType<typeof setInterval> | null = null;
let _visibilityHandler: (() => void) | null = null;

const DELETION_TTL_MS = 15_000;
const ERROR_TTL_MS = 30_000;
const SWEEP_INTERVAL_MS = 5_000;

/** Single periodic sweep that expires old deletions and errors. */
function startSweep() {
  if (_sweepInterval) return;
  _sweepInterval = setInterval(() => {
    const now = Date.now();
    const { recentDeletions, recentErrors } = useUploadStore.getState();
    const filteredDeletions = recentDeletions.filter((d) => now - d.addedAt < DELETION_TTL_MS);
    const filteredErrors = recentErrors.filter((e) => now - e.addedAt < ERROR_TTL_MS);
    if (filteredDeletions.length !== recentDeletions.length || filteredErrors.length !== recentErrors.length) {
      useUploadStore.setState({ recentDeletions: filteredDeletions, recentErrors: filteredErrors });
    }
  }, SWEEP_INTERVAL_MS);
}

function stopSweep() {
  if (_sweepInterval) {
    clearInterval(_sweepInterval);
    _sweepInterval = null;
  }
}

function startPolling() {
  if (_pollInterval) return;
  _pollInterval = setInterval(() => {
    useUploadStore.getState().refreshQueue();
    useUploadStore.getState().refreshSyncCount();
  }, 10_000);
}

function stopPolling() {
  if (_pollInterval) {
    clearInterval(_pollInterval);
    _pollInterval = null;
  }
}

function handleVisibilityChange() {
  if (document.visibilityState === "visible") {
    // Fetch immediately on restore, then resume polling
    useUploadStore.getState().refreshQueue();
    useUploadStore.getState().refreshSyncCount();
    startPolling();
  } else {
    stopPolling();
  }
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useUploadStore = create<UploadStore>((set, get) => ({
  // -- Defaults --
  queue: [],
  activeProgress: {},
  pendingSyncCount: 0,
  recentDeletions: [],
  recentErrors: [],
  isLoading: false,
  error: null,

  // -- Actions --

  initialize: async () => {
    set({ isLoading: true, error: null });
    try {
      const [queueResult, syncResult] = await Promise.allSettled([
        commands.getUploadQueue(),
        commands.getPendingSyncCount(),
      ]);
      set({
        queue: queueResult.status === "fulfilled" ? queueResult.value : [],
        pendingSyncCount: syncResult.status === "fulfilled" ? syncResult.value : 0,
        isLoading: false,
        error: queueResult.status === "rejected" ? errorMessage(queueResult.reason) : null,
      });
    } catch (err) {
      set({ isLoading: false, error: errorMessage(err) });
    }

    // Listen to upload:progress events from the Rust S3 pusher
    if (!_unlistenFn) {
      _unlistenFn = await listen<UploadProgressEvent>(
        EVENTS.UPLOAD_PROGRESS,
        (event) => {
          const progress = event.payload;
          // Prune completed uploads from activeProgress to avoid unbounded growth
          if (
            progress.file_name === "complete" &&
            progress.bytes_transferred === progress.total_bytes
          ) {
            set((s) => {
              const { [progress.episode_id]: _, ...rest } = s.activeProgress;
              return { activeProgress: rest };
            });
          } else {
            set((s) => ({
              activeProgress: {
                ...s.activeProgress,
                [progress.episode_id]: progress,
              },
            }));
          }
        },
      );
    }

    // Listen to deletion:complete events from the Rust S3 deletion loop
    if (!_unlistenDeletionFn) {
      _unlistenDeletionFn = await listen<DeletionEvent>(
        EVENTS.DELETION_COMPLETE,
        (event) => {
          set((s) => ({
            recentDeletions: [...s.recentDeletions, { event: event.payload, addedAt: Date.now() }],
          }));
        },
      );
    }

    // Listen to upload:error events from the Rust S3 pusher
    if (!_unlistenErrorFn) {
      _unlistenErrorFn = await listen<UploadErrorEvent>(
        EVENTS.UPLOAD_ERROR,
        (event) => {
          set((s) => ({
            recentErrors: [...s.recentErrors, { event: event.payload, addedAt: Date.now() }],
          }));
          // Immediately refresh queue to pick up the new failed status
          get().refreshQueue();
        },
      );
    }

    // Poll queue state every 10 seconds (pauses when tab is hidden)
    startPolling();
    startSweep();
    if (!_visibilityHandler) {
      _visibilityHandler = handleVisibilityChange;
      document.addEventListener("visibilitychange", _visibilityHandler);
    }
  },

  dispose: () => {
    if (_unlistenFn) {
      _unlistenFn();
      _unlistenFn = null;
    }
    if (_unlistenDeletionFn) {
      _unlistenDeletionFn();
      _unlistenDeletionFn = null;
    }
    if (_unlistenErrorFn) {
      _unlistenErrorFn();
      _unlistenErrorFn = null;
    }
    stopPolling();
    stopSweep();
    if (_visibilityHandler) {
      document.removeEventListener("visibilitychange", _visibilityHandler);
      _visibilityHandler = null;
    }
  },

  refreshQueue: async () => {
    try {
      const queue = await commands.getUploadQueue();
      set({ queue });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  queueUpload: async (params) => {
    try {
      await commands.queueEpisodeUpload(params);
      // Refresh to pick up the new item
      const queue = await commands.getUploadQueue();
      set({ queue });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  cancelUpload: async (uploadId: string) => {
    try {
      await commands.cancelUpload(uploadId);
      // Refresh to reflect deletion
      const queue = await commands.getUploadQueue();
      set({ queue });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  retryAllFailed: async () => {
    try {
      await commands.retryFailedUploads();
      // Refresh to pick up the reset items
      const queue = await commands.getUploadQueue();
      set({ queue });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  refreshSyncCount: async () => {
    try {
      const count = await commands.getPendingSyncCount();
      set({ pendingSyncCount: count });
    } catch {
      // Swallow -- sync count is non-critical UI decoration
    }
  },
}));

// ---------------------------------------------------------------------------
// Derived selectors (used with useUploadStore(selector))
// ---------------------------------------------------------------------------

/** Items currently being uploaded. */
export const selectUploading = (s: UploadStore) =>
  s.queue.filter((i) => i.status === "in_progress");

/** Items waiting to upload. */
export const selectPending = (s: UploadStore) =>
  s.queue.filter((i) => i.status === "pending");

/** Completed uploads (for history). */
export const selectCompleted = (s: UploadStore) =>
  s.queue.filter((i) => i.status === "completed");

/** Failed uploads. */
export const selectFailed = (s: UploadStore) =>
  s.queue.filter((i) => i.status === "failed");

/** Total bytes queued across all non-completed items. */
export const selectTotalBytesQueued = (s: UploadStore) =>
  s.queue.reduce((sum, i) => sum + i.total_bytes, 0);

/** Total bytes transferred across all items. */
export const selectTotalBytesTransferred = (s: UploadStore) =>
  s.queue.reduce((sum, i) => sum + i.transferred_bytes, 0);

/** Upload queue depth (pending + in_progress). */
export const selectUploadQueueDepth = (s: UploadStore) =>
  s.queue.filter(
    (i) => i.status === "pending" || i.status === "in_progress",
  ).length;
