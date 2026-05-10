/**
 * Zustand store for Dora session lifecycle management.
 *
 * Manages session state (idle -> starting -> running -> stopping/crashed),
 * pre-flight checks, startup progress, dataflow health, log streaming,
 * and top-level app navigation.
 *
 * Event listeners subscribe to Tauri events emitted by the Rust backend
 * (session_progress, health_update, session_crashed, log_entry).
 */

import { create } from "zustand";
import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  AppPage,
  SessionStatus,
  SessionProgress,
  PreflightCheck,
  PreflightStatus,
  LogEntry,
  DataflowHealth,
  ArmHealthEvent,
  CanHealthEvent,
} from "@/lib/types";
import { useDoraStore } from "@/stores/doraStore";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Check if a PreflightStatus represents a passed check. */
function isCheckPassed(status: PreflightStatus): boolean {
  return status.type === "passed";
}

/** Maximum number of log entries to keep in memory. */
const LOG_BUFFER_MAX = 10_000;
/** Number of oldest entries to drop when buffer overflows. */
const LOG_BUFFER_DROP = 1_000;

// ---------------------------------------------------------------------------
// State interface
// ---------------------------------------------------------------------------

interface SessionState {
  // Navigation
  currentPage: AppPage;
  previousPage: AppPage | null;

  // Session lifecycle
  sessionStatus: SessionStatus;
  startupProgress: SessionProgress[];

  // Pre-flight
  preflightChecks: PreflightCheck[];
  preflightPassing: boolean;

  // Health
  dataflowHealth: DataflowHealth | null;
  armHealth: ArmHealthEvent | null;
  canHealth: CanHealthEvent | null;

  // Logs
  logEntries: LogEntry[];
  logFilter: { node: string | null; level: string | null; search: string };
  logStreamActive: boolean;

  // Session info
  sessionYaml: string | null;
  crashError: string | null;
  hadActiveRecording: boolean;

  // Session timing
  sessionStartedAt: number | null;

  // Session badge
  badgeExpanded: boolean;

  // Actions
  navigate: (page: AppPage) => void;
  goBack: () => void;
  runPreflightChecks: () => Promise<void>;
  startSession: () => Promise<void>;
  stopSession: () => Promise<void>;
  restartSession: () => Promise<void>;
  fetchSessionState: () => Promise<void>;
  fetchSessionYaml: () => Promise<void>;

  // Log actions
  startLogStream: (node?: string) => Promise<void>;
  stopLogStream: () => Promise<void>;
  setLogFilter: (filter: Partial<SessionState["logFilter"]>) => void;
  clearLogs: () => void;

  // Badge
  toggleBadge: () => void;

  // Event listener setup/teardown
  initialize: () => void;
  dispose: () => void;
}

// ---------------------------------------------------------------------------
// Unlisten function storage (module-level to avoid storing in Zustand state)
// ---------------------------------------------------------------------------

let unlistenFns: UnlistenFn[] = [];
let pendingListens: Promise<UnlistenFn>[] = [];
let disposed = false;

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useSessionStore = create<SessionState>()((set, get) => ({
  // -- Navigation defaults --
  currentPage: "dashboard",
  previousPage: null,

  // -- Session lifecycle defaults --
  sessionStatus: "idle",
  startupProgress: [],

  // -- Pre-flight defaults --
  preflightChecks: [],
  preflightPassing: false,

  // -- Health defaults --
  dataflowHealth: null,
  armHealth: null,
  canHealth: null,

  // -- Log defaults --
  logEntries: [],
  logFilter: { node: null, level: null, search: "" },
  logStreamActive: false,

  // -- Session info defaults --
  sessionYaml: null,
  crashError: null,
  hadActiveRecording: false,

  // -- Session timing defaults --
  sessionStartedAt: null,

  // -- Badge defaults --
  badgeExpanded: false,

  // -- Actions --

  navigate: (page: AppPage) => {
    const prev = get().currentPage;
    if (prev !== page) {
      set({ currentPage: page, previousPage: prev });
    }
  },

  goBack: () => {
    const prev = get().previousPage;
    if (prev) {
      set({ currentPage: prev, previousPage: null });
    }
  },

  runPreflightChecks: async () => {
    try {
      const checks = await invoke<PreflightCheck[]>("run_preflight_checks");
      const preflightPassing = checks.every(
        (check) => !check.is_critical || isCheckPassed(check.status),
      );
      set({ preflightChecks: checks, preflightPassing });
    } catch (error) {
      console.error("Pre-flight checks failed:", error);
      set({ preflightPassing: false });
    }
  },

  startSession: async () => {
    set({ sessionStatus: "starting", startupProgress: [], crashError: null });
    try {
      await invoke<void>("start_dora_session");
    } catch (error) {
      console.error("Start session failed:", error);
      set({
        sessionStatus: "idle",
        crashError: typeof error === "string" ? error : String(error),
      });
    }
  },

  stopSession: async () => {
    set({ sessionStatus: "stopping" });
    try {
      await invoke<void>("stop_dora_session");
      set({ sessionStatus: "idle", sessionStartedAt: null });
    } catch (error) {
      console.error("Stop session failed:", error);
      // Still set to idle -- if stop fails the session is likely already gone
      set({ sessionStatus: "idle", sessionStartedAt: null });
    }
    useDoraStore.setState({ expectedCameras: [] });
  },

  restartSession: async () => {
    set({ sessionStatus: "starting", startupProgress: [], crashError: null });
    try {
      await invoke<void>("restart_dora_session");
    } catch (error) {
      console.error("Restart session failed:", error);
      set({
        sessionStatus: "idle",
        crashError: typeof error === "string" ? error : String(error),
      });
    }
  },

  fetchSessionState: async () => {
    try {
      const state = await invoke<{ status: SessionStatus }>("get_session_state");
      set({ sessionStatus: state.status });
    } catch (error) {
      console.error("Fetch session state failed:", error);
    }
  },

  fetchSessionYaml: async () => {
    try {
      const yaml = await invoke<string>("get_session_yaml");
      set({ sessionYaml: yaml });
    } catch (error) {
      console.error("Fetch session YAML failed:", error);
      set({ sessionYaml: null });
    }
  },

  // -- Log actions --

  startLogStream: async (node?: string) => {
    try {
      await invoke<void>("start_log_stream", { node: node ?? null });
      set({ logStreamActive: true });
    } catch (error) {
      console.error("Start log stream failed:", error);
    }
  },

  stopLogStream: async () => {
    try {
      await invoke<void>("stop_log_stream");
      set({ logStreamActive: false });
    } catch (error) {
      console.error("Stop log stream failed:", error);
    }
  },

  setLogFilter: (filter) => {
    set((s) => ({
      logFilter: { ...s.logFilter, ...filter },
    }));
  },

  clearLogs: () => {
    set({ logEntries: [] });
  },

  // -- Badge --

  toggleBadge: () => {
    set((s) => ({ badgeExpanded: !s.badgeExpanded }));
  },

  // -- Event listener setup/teardown --

  initialize: () => {
    // Clean up any existing listeners first
    for (const fn of unlistenFns) fn();
    unlistenFns = [];
    pendingListens = [];
    disposed = false;

    /** Track a listen() promise: if disposed before it resolves, unlisten immediately. */
    const trackListen = (promise: Promise<UnlistenFn>) => {
      pendingListens.push(promise);
      promise.then((fn) => {
        if (disposed) fn();
        else unlistenFns.push(fn);
      });
    };

    // Session progress events
    trackListen(listen<SessionProgress>("dora:session_progress", (event) => {
      const progress = event.payload;
      set((s) => {
        // Update existing step or append
        const existing = s.startupProgress.findIndex((p) => p.step === progress.step);
        const updated =
          existing >= 0
            ? s.startupProgress.map((p, i) => (i === existing ? progress : p))
            : [...s.startupProgress, progress];

        // When step "ready" is complete, session is running
        const isNowRunning =
          progress.step === "ready" && progress.status === "complete";
        const newStatus = isNowRunning ? "running" : s.sessionStatus;

        return {
          startupProgress: updated,
          sessionStatus: newStatus,
          ...(isNowRunning && !s.sessionStartedAt ? { sessionStartedAt: Date.now() } : {}),
        };
      });
    }));

    // Health update events
    trackListen(listen<DataflowHealth>("dora:health_update", (event) => {
      set({ dataflowHealth: event.payload });
    }));

    // Arm health events (per-arm leader/follower connection status)
    trackListen(listen<ArmHealthEvent>("dora:arm_health", (event) => {
      set({ armHealth: event.payload });
    }));

    // CAN bus health events
    trackListen(listen<CanHealthEvent>("dora:can_health", (event) => {
      set({ canHealth: event.payload });
    }));

    // Session crash events
    trackListen(listen<{ error: string; had_active_recording: boolean }>(
      "dora:session_crashed",
      (event) => {
        set({
          sessionStatus: "crashed",
          crashError: event.payload.error,
          hadActiveRecording: event.payload.had_active_recording,
          sessionStartedAt: null,
        });
      },
    ));

    // Expected cameras event — emitted after YAML generation with the list
    // of camera names the dataflow is configured to produce.
    trackListen(listen<{ cameras: string[] }>("dora:expected_cameras", (event) => {
      useDoraStore.setState({ expectedCameras: event.payload.cameras });
    }));

    // Log batch events (entries arrive in batches of up to 50, every ~100ms)
    // All entries are stored unfiltered — display-time filtering is done in
    // the LogViewer component. This prevents data loss when filters change.
    trackListen(listen<LogEntry[]>("dora:log_batch", (event) => {
      const batch = event.payload;
      if (!batch || batch.length === 0) return;

      set((s) => {
        const entries = [...s.logEntries, ...batch];
        if (entries.length > LOG_BUFFER_MAX) {
          entries.splice(0, entries.length - LOG_BUFFER_MAX + LOG_BUFFER_DROP);
        }
        return { logEntries: entries };
      });
    }));
  },

  dispose: () => {
    disposed = true;
    for (const fn of unlistenFns) fn();
    unlistenFns = [];
    // Unlisten any that are still resolving
    for (const p of pendingListens) {
      p.then((fn) => fn()).catch(() => {});
    }
    pendingListens = [];
  },
}));
