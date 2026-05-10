/**
 * Zustand store for the task queue -- drives the task list UI.
 *
 * Fetches assigned collections from the API, caches task details,
 * and manages the currently selected task context that flows through
 * to Rust/IPC for recording metadata.
 *
 * Episode tracking: currentEpisodeIndex auto-increments after each
 * completed episode. completeEpisode passes summary data directly to
 * the Rust finalize command (no intermediate store read -- avoids race).
 */

import { create } from "zustand";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  CollectionResponse,
  TaskResponse,
  TaskContext,
  EpisodeRecord,
  ApiConnectivity,
} from "@/lib/tauri";
import { commands, EVENTS } from "@/lib/tauri";
import { errorMessage } from "@/lib/utils";
import { useDoraStore } from "@/stores/doraStore";
import { sanitizeDatasetName } from "@/lib/utils";
import { toast } from "sonner";

// ---------------------------------------------------------------------------
// Episode summary (returned after each recording completes)
// ---------------------------------------------------------------------------

export interface EpisodeSummary {
  episodeIndex: number;
  durationSecs: number;
  frameCount: number;
  datasetPath: string;
}

// ---------------------------------------------------------------------------
// Store interface
// ---------------------------------------------------------------------------

interface TaskStore {
  collections: CollectionResponse[];
  selectedCollection: CollectionResponse | null;
  taskDetails: Record<string, TaskResponse>; // cached by task_id
  taskContext: TaskContext | null;
  isLoading: boolean;
  error: string | null;

  // Offline cache tracking
  isCached: boolean;
  lastFetchedAt: number; // epoch ms

  // Episode tracking
  currentEpisodeIndex: number;
  lastEpisodeSummary: EpisodeSummary | null;

  // Preview (read-only, no Rust side effects)
  previewedCollectionId: string | null;
  previewedTask: TaskResponse | null;
  previewLoading: boolean;

  // Episode history (from Rust in-memory store)
  episodes: EpisodeRecord[];
  globalEpisodes: EpisodeRecord[];

  // Actions
  fetchCollections: () => Promise<void>;
  previewCollection: (collection: CollectionResponse) => Promise<void>;
  clearPreview: () => void;
  selectCollection: (collection: CollectionResponse) => Promise<void>;
  clearSelection: () => Promise<void>;
  restoreTaskContext: () => Promise<void>;
  refreshCollections: () => Promise<void>;

  // Collection lifecycle
  completeCurrentCollection: () => Promise<void>;
  resumeCurrentCollection: () => Promise<void>;

  // Episode actions
  startTaskRecording: () => Promise<void>;
  completeEpisode: (summary: EpisodeSummary) => void;
  advanceEpisodeIndex: (completedIndex: number) => void;

  // Episode history actions
  loadEpisodes: (collectionId?: string) => Promise<void>;
  deleteEpisode: (episodeId: string) => Promise<void>;

  // Event-driven sync listeners
  startEventListeners: () => void;
  stopEventListeners: () => void;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Find the lowest non-negative index not present in the given episodes. */
function findNextAvailableIndex(
  episodes: { episode_index: number }[],
): number {
  const indices = new Set(episodes.map((e) => e.episode_index));
  let idx = 0;
  while (indices.has(idx)) idx++;
  return idx;
}

/** Extract required camera role names from task.robot_config.cameras[]. */
function extractTaskCameraRoles(robotConfig: unknown): string[] {
  if (!robotConfig || typeof robotConfig !== "object") return [];
  const cfg = robotConfig as { cameras?: Array<{ name?: unknown }> };
  if (!Array.isArray(cfg.cameras)) return [];
  return cfg.cameras
    .map((c) => (typeof c?.name === "string" ? c.name : null))
    .filter((name): name is string => !!name);
}

// ---------------------------------------------------------------------------
// Module-level event listener handles (not in Zustand to avoid re-renders)
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Task details LRU cache (prevents unbounded growth)
// ---------------------------------------------------------------------------

const MAX_TASK_DETAILS_CACHE = 50;
const _taskDetailsOrder: string[] = [];

/** Cache a task detail, evicting the oldest entry if over limit. */
function cacheTaskDetail(
  current: Record<string, TaskResponse>,
  taskId: string,
  detail: TaskResponse,
): Record<string, TaskResponse> {
  // Move to end if already present
  const idx = _taskDetailsOrder.indexOf(taskId);
  if (idx >= 0) _taskDetailsOrder.splice(idx, 1);
  _taskDetailsOrder.push(taskId);

  const updated = { ...current, [taskId]: detail };

  // Evict oldest entries over limit
  while (_taskDetailsOrder.length > MAX_TASK_DETAILS_CACHE) {
    const evicted = _taskDetailsOrder.shift()!;
    delete updated[evicted];
  }
  return updated;
}

let _unlistenSyncDrained: UnlistenFn | null = null;
let _unlistenConnectivity: UnlistenFn | null = null;
let _listenersStopped = false;

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useTaskStore = create<TaskStore>((set, get) => ({
  // -- Defaults --
  collections: [],
  selectedCollection: null,
  taskDetails: {},
  taskContext: null,
  isLoading: false,
  error: null,

  // -- Offline cache defaults --
  isCached: false,
  lastFetchedAt: 0,

  // -- Preview defaults --
  previewedCollectionId: null,
  previewedTask: null,
  previewLoading: false,

  // -- Episode tracking defaults --
  currentEpisodeIndex: 0,
  lastEpisodeSummary: null,

  // -- Episode history defaults --
  episodes: [],
  globalEpisodes: [],

  // -- Actions --

  fetchCollections: async () => {
    set({ isLoading: true, error: null });
    try {
      const resp = await commands.fetchCollections();
      const collections = resp.data;
      // Sort by priority descending (highest priority first)
      collections.sort((a, b) => b.priority - a.priority);

      // Augment each collection's completed_episodes with unsynced local count
      // so offline episodes don't cause count regression in the UI.
      await Promise.all(
        collections.map(async (c) => {
          try {
            c.completed_episodes = await commands.getEffectiveEpisodeCount(
              c.id,
              c.completed_episodes,
            );
          } catch {
            // Non-fatal: keep server count as-is
          }
        }),
      );

      set({ collections, isLoading: false, isCached: resp.from_cache, lastFetchedAt: Date.now() });
    } catch (err) {
      set({ isLoading: false, error: errorMessage(err) });
    }
  },

  previewCollection: async (collection: CollectionResponse) => {
    const cached = get().taskDetails[collection.task_id];
    if (cached) {
      // Fast path: skip loading flash entirely — cameras stay alive
      set({
        previewedCollectionId: collection.id,
        previewedTask: cached,
        previewLoading: false,
      });
    } else {
      // Slow path: show loading while fetching
      set({ previewedCollectionId: collection.id, previewLoading: true });
    }

    try {
      let taskDetail = cached;
      if (!taskDetail) {
        taskDetail = await commands.getTaskDetails(collection.task_id);
        set((s) => ({
          taskDetails: cacheTaskDetail(s.taskDetails, collection.task_id, taskDetail),
        }));

        // Staleness guard: abort if user clicked a different task while fetching
        if (get().previewedCollectionId !== collection.id) return;

        set({ previewedTask: taskDetail, previewLoading: false });
      }

      // Auto-select: opening a task detail panel also selects it for recording.
      // Skip if already selected to avoid redundant Rust IPC calls.
      // Also skip when a session is running with an active task context —
      // previewing a different task must not silently replace the recording context.
      const { useSessionStore } = await import("@/stores/sessionStore");
      const sessionRunning = useSessionStore.getState().sessionStatus === "running";
      const hasActiveContext = !!get().taskContext;
      if (get().selectedCollection?.id !== collection.id) {
        if (!sessionRunning || !hasActiveContext) {
          get().selectCollection(collection).catch(() => {
            // Selection failure is non-fatal — preview still works
          });
        }
      }
    } catch (err) {
      // Only set error if this is still the active preview
      if (get().previewedCollectionId === collection.id) {
        set({ previewLoading: false, error: errorMessage(err) });
      }
    }
  },

  clearPreview: () => {
    set({ previewedCollectionId: null, previewedTask: null });
  },

  selectCollection: async (collection: CollectionResponse) => {
    set({ error: null });
    try {
      // Fetch and cache task details if not already cached
      let taskDetail = get().taskDetails[collection.task_id];
      if (!taskDetail) {
        taskDetail = await commands.getTaskDetails(collection.task_id);
        set((s) => ({
          taskDetails: cacheTaskDetail(s.taskDetails, collection.task_id, taskDetail),
        }));
      }

      // Call selectTask with readiness gate (may fail with NOT_CONNECTED / LEASE_NOT_HELD)
      await commands.selectTask({
        collectionId: collection.id,
        taskId: collection.task_id,
        datasetName: collection.dataset_name ?? collection.name ?? "",
        taskDescription: taskDetail.description ?? taskDetail.name,
        targetEpisodes: collection.target_episodes,
        // Required camera roles for this task (from robot_config.cameras[].name).
        // Rust uses this to filter active assignments during session startup.
        cameras: extractTaskCameraRoles(taskDetail.robot_config),
        setupNotes: taskDetail.setup_notes ?? undefined,
        objectsList: taskDetail.objects_list ?? undefined,
        expectedActionSequence: taskDetail.expected_action_sequence ?? undefined,
        taskType: taskDetail.task_type,
        modelId: taskDetail.model_id ?? undefined,
        evalCriteria: taskDetail.eval_criteria ?? undefined,
        targetTrials: collection.target_trials ?? undefined,
        completedTrials: collection.completed_trials ?? undefined,
        usePyrealsense: (taskDetail.robot_config as Record<string, unknown> | null)?.use_pyrealsense === true ? true : undefined,
      });

      // Parallel: these are independent — getTaskContext reads Rust state,
      // listLocalEpisodes reads SQLite
      const [ctx, episodes] = await Promise.all([
        commands.getTaskContext(),
        commands.listLocalEpisodes(collection.id).catch(() => [] as EpisodeRecord[]),
      ]);

      const nextEpisodeIndex = episodes.length > 0
        ? findNextAvailableIndex(episodes)
        : collection.completed_episodes;

      set({
        selectedCollection: collection,
        taskContext: ctx,
        currentEpisodeIndex: nextEpisodeIndex,
        lastEpisodeSummary: null,
        episodes,
      });
    } catch (err) {
      // On readiness gate failure, set error but keep selection UI state
      // so the user can see what they tried to select.
      set({ error: errorMessage(err) });
    }
  },

  clearSelection: async () => {
    try {
      await commands.clearTaskContext();
    } catch {
      // Best-effort -- clear local state regardless
    }
    set({
      selectedCollection: null,
      taskContext: null,
      error: null,
      currentEpisodeIndex: 0,
      lastEpisodeSummary: null,
    });
  },

  restoreTaskContext: async () => {
    try {
      const ctx = await commands.getTaskContext();
      if (ctx) {
        const collection = get().collections.find((c) => c.id === ctx.collection_id);
        set({ taskContext: ctx, selectedCollection: collection ?? null });
        // Load episodes so the recording view has episode counts
        try {
          const episodes = await commands.listLocalEpisodes(ctx.collection_id);
          set({ episodes, currentEpisodeIndex: findNextAvailableIndex(episodes) });
        } catch {
          // Non-fatal
        }
      }
    } catch {
      // Rust context not available — nothing to restore
    }
  },

  refreshCollections: async () => {
    try {
      const resp = await commands.fetchCollections();
      const collections = resp.data;
      collections.sort((a, b) => b.priority - a.priority);

      // Augment each collection's completed_episodes with unsynced local count
      // so offline episodes don't cause count regression in the UI.
      await Promise.all(
        collections.map(async (c) => {
          try {
            c.completed_episodes = await commands.getEffectiveEpisodeCount(
              c.id,
              c.completed_episodes,
            );
          } catch {
            // Non-fatal: keep server count as-is
          }
        }),
      );

      const { selectedCollection } = get();
      // Keep selectedCollection in sync with the refreshed API data
      const updated = selectedCollection
        ? collections.find((c) => c.id === selectedCollection.id) ?? null
        : null;
      set({ collections, selectedCollection: updated, isCached: resp.from_cache, lastFetchedAt: Date.now() });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  completeCurrentCollection: async () => {
    const { selectedCollection } = get();
    if (!selectedCollection) return;
    await commands.completeCollection(selectedCollection.id);
    await get().refreshCollections();
  },

  resumeCurrentCollection: async () => {
    const { selectedCollection } = get();
    if (!selectedCollection) return;
    await commands.resumeCollection(selectedCollection.id);
    await get().refreshCollections();
  },

  // -- Episode actions --

  startTaskRecording: async () => {
    const { taskContext, currentEpisodeIndex } = get();
    if (!taskContext) return;

    useDoraStore.setState({ _discardRequested: false });

    // Best-effort hint only. Rust resolves authoritative recorder cameras from
    // active role assignments + task context to match YAML wiring exactly.
    const cameras = useDoraStore.getState().availableCameras;

    const datasetName = sanitizeDatasetName(
      taskContext.dataset_name || taskContext.task_description || "unnamed-task"
    );

    await commands.startRecording({
      datasetPath: datasetName,
      task: taskContext.task_description,
      cameras,
      episodeIndex: currentEpisodeIndex,
    });
  },

  completeEpisode: (summary: EpisodeSummary) => {
    const { selectedCollection } = get();
    if (!summary || !selectedCollection) return;

    // Fire finalization with captured values (not from store -- avoids race)
    commands
      .finalizeEpisode({
        episodeIndex: summary.episodeIndex,
        collectionId: selectedCollection.id,
        datasetPath: summary.datasetPath,
        durationSecs: summary.durationSecs,
        frameCount: summary.frameCount,
      })
      .then(async () => {
        // Refresh episode lists in parallel (avoids sequential IPC blocking)
        const [episodes, globalEpisodes] = await Promise.all([
          commands.listLocalEpisodes(selectedCollection.id),
          commands.listLocalEpisodes(),
        ]);
        set({ episodes, globalEpisodes });
        // Note: do NOT call refreshCollections() here — the optimistic count
        // set below is already correct, and the server may not have the episode
        // yet (offline). The sync:drained or connectivity:changed events will
        // trigger a refresh when the server catches up.
      })
      .catch((err) => {
        console.error("Episode finalization failed:", err);
      });

    // Advance to next available index (may fill a gap from a prior deletion).
    // We optimistically add the just-completed index to the known set and
    // find the next gap. The episode list refresh in the .then() above will
    // correct this if needed.
    const { episodes: currentEpisodes } = get();
    const withNew = [
      ...currentEpisodes,
      { episode_index: summary.episodeIndex },
    ];
    set((s) => ({
      currentEpisodeIndex: findNextAvailableIndex(withNew),
      lastEpisodeSummary: null,
      collections: s.collections.map((c) =>
        c.id === selectedCollection.id
          ? { ...c, completed_episodes: c.completed_episodes + 1 }
          : c,
      ),
    }));

    // Show toast notification
    const m = Math.floor(summary.durationSecs / 60);
    const s = Math.floor(summary.durationSecs % 60);
    const duration = `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
    toast.success(`Episode ${summary.episodeIndex + 1} saved`, {
      description: `${duration} · ${summary.frameCount.toLocaleString()} frames`,
    });
  },

  /**
   * Advance currentEpisodeIndex after an episode is finalized outside of
   * the normal completeEpisode flow (e.g. eval trial finalization).
   */
  advanceEpisodeIndex: (completedIndex: number) => {
    const { episodes: currentEpisodes } = get();
    const withNew = [
      ...currentEpisodes,
      { episode_index: completedIndex },
    ];
    set({ currentEpisodeIndex: findNextAvailableIndex(withNew) });
  },

  // -- Episode history actions --

  loadEpisodes: async (collectionId?: string) => {
    try {
      if (collectionId) {
        const episodes = await commands.listLocalEpisodes(collectionId);
        set({ episodes });
      } else {
        const globalEpisodes = await commands.listLocalEpisodes();
        set({ globalEpisodes });
      }
    } catch (err) {
      console.error("Failed to load episodes:", err);
    }
  },

  deleteEpisode: async (episodeId: string) => {
    try {
      await commands.deleteEpisode(episodeId);
      const { selectedCollection } = get();
      if (selectedCollection) {
        const episodes = await commands.listLocalEpisodes(
          selectedCollection.id,
        );
        set((s) => ({
          episodes,
          // Fill the gap left by the deleted episode
          currentEpisodeIndex: findNextAvailableIndex(episodes),
          collections: s.collections.map((c) =>
            c.id === selectedCollection.id
              ? { ...c, completed_episodes: Math.max(0, c.completed_episodes - 1) }
              : c,
          ),
        }));
        // Note: do NOT call refreshCollections() here — the optimistic
        // decrement is correct. Event-driven refresh will catch up.
      }
      const globalEpisodes = await commands.listLocalEpisodes();
      set({ globalEpisodes });
    } catch (err) {
      set({ error: errorMessage(err) });
      throw err;
    }
  },

  // -- Event-driven collection refresh --

  startEventListeners: () => {
    _listenersStopped = false;

    // Listen for sync:drained — offline episodes have been pushed to server
    if (!_unlistenSyncDrained) {
      listen(EVENTS.SYNC_DRAINED, () => {
        get().refreshCollections();
      }).then((fn) => {
        if (_listenersStopped) fn();
        else _unlistenSyncDrained = fn;
      });
    }

    // Listen for connectivity:changed — refresh when coming back online
    // Debounce: skip if we fetched less than 10s ago to avoid thundering herd
    if (!_unlistenConnectivity) {
      listen<ApiConnectivity>(EVENTS.CONNECTIVITY_CHANGED, (event) => {
        if (event.payload.online) {
          const elapsed = Date.now() - get().lastFetchedAt;
          if (elapsed > 10_000) {
            get().refreshCollections();
          }
        }
      }).then((fn) => {
        if (_listenersStopped) fn();
        else _unlistenConnectivity = fn;
      });
    }
  },

  stopEventListeners: () => {
    _listenersStopped = true;
    if (_unlistenSyncDrained) {
      _unlistenSyncDrained();
      _unlistenSyncDrained = null;
    }
    if (_unlistenConnectivity) {
      _unlistenConnectivity();
      _unlistenConnectivity = null;
    }
  },
}));
