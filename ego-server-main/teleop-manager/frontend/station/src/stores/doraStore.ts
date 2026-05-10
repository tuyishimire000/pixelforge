/**
 * Zustand store for Dora status state -- updated at ~5Hz from Rust status events.
 *
 * Separate from cameraStore to prevent 15-30Hz camera frame updates
 * from re-rendering status components (connection, lease, recording, teleop).
 *
 * All actions use the type-safe commands wrapper from @/lib/tauri.
 */

import { create } from "zustand";
import { subscribeWithSelector } from "zustand/middleware";
import type {
  ArmInfo,
  CameraHealthStatus,
  ConnectionStatus,
  DoraStatusPayload,
  MotorHealthMap,
  StartRecordingParams,
} from "@/lib/tauri";
import { commands } from "@/lib/tauri";
import { sanitizeDatasetName } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Per-camera recording stats (from Rust encoder)
// ---------------------------------------------------------------------------

export interface CameraRecordingStats {
  name: string;
  frames_pushed: number;
  frames_written: number;
  frames_dropped: number;
  queue_depth: number;
}

// ---------------------------------------------------------------------------
// State interface
// ---------------------------------------------------------------------------

export interface DoraState {
  // Connection slice
  connectionStatus: ConnectionStatus;
  reconnectAttempt: number;
  /** True when the user explicitly clicked disconnect (suppresses auto-reconnect). */
  _userDisconnected: boolean;

  // Lease slice
  leaseHeld: boolean;
  leaseAcquiring: boolean;
  leaseId: string | null;
  leaseHolder: string | null;

  // Recording slice
  isRecording: boolean;
  recordingState: "idle" | "recording" | "finalizing" | "error";
  frameCount: number;
  durationSecs: number;
  memoryMb: number;
  encodingProgress: number | null;
  episodeIndex: number;
  datasetPath: string;
  recordingError: string | null;
  /** Per-camera encoder stats (pushed/written/dropped/queue depth). */
  cameraRecordingStats: CameraRecordingStats[];

  // Teleop slice
  teleopEnabled: boolean;
  leaderConnected: boolean;
  followerConnected: boolean;
  trackingError: number;

  // Dynamic hardware slice
  availableCameras: string[];
  /** Camera names expected from the dataflow YAML (set on session start). */
  expectedCameras: string[];
  bimanual: boolean;
  arms: ArmInfo[];
  /** Camera health status from camera nodes (reconnection state). */
  cameraHealth: Record<string, CameraHealthStatus>;

  // Motor health slice
  motorHealth: MotorHealthMap;
  thermalShutdown: boolean;

  // Control mode slice
  controlMode: "teleop" | "policy";
  modelLoaded: boolean;

  // Inference metrics slice
  inferenceMs: number;
  chunkSize: number;
  actionsPerSec: number;
  inferenceMode: string;
  policyName: string;
  loadingStage: string;
  gpuUtilizationPct: number | null;
  vramUsedMb: number | null;
  vramTotalMb: number | null;
  maxClampDeg: number;
  inferenceError: string | null;

  // GPU availability (set on startup, used to hide eval features on no-GPU stations)
  gpuAvailable: boolean;

  /** True after discardRecording() is called, consumed by the TaskRecordingView idle-transition effect. Reset on new recording start as safety net. */
  _discardRequested: boolean;

  /** True when the operator tried to stop a short episode (<5s) and needs to confirm. */
  _shortEpisodeConfirmPending: boolean;

  // Resolved recording path from Rust backend
  defaultRecordingPath: string;

  // Pending recording params (editable from the panel, shared with shortcuts)
  pendingDatasetName: string | null; // null = use default
  pendingTaskDescription: string;

  // Actions
  initGpuAvailable: () => Promise<void>;
  initRecordingPath: () => Promise<void>;
  setPendingDatasetName: (name: string | null) => void;
  setPendingTaskDescription: (desc: string) => void;
  /** Single entry point for starting a recording — used by both UI and shortcuts. */
  startCurrentRecording: () => Promise<void>;
  updateFromStatus: (payload: DoraStatusPayload) => void;
  connect: (socketPath: string) => Promise<void>;
  disconnect: () => Promise<void>;
  acquireLease: (clientName?: string) => Promise<void>;
  releaseLease: () => Promise<void>;
  startRecording: (params: StartRecordingParams) => Promise<void>;
  stopRecording: () => Promise<void>;
  /** Check duration and gate short episodes behind confirmation when a task is active. */
  requestStopRecording: () => Promise<void>;
  confirmStopRecording: () => Promise<void>;
  cancelStopConfirm: () => void;
  discardRecording: () => Promise<void>;
  toggleTeleop: () => Promise<void>;
  emergencyStop: () => Promise<void>;
  setControlMode: (mode: "teleop" | "policy") => Promise<void>;
  toggleControlMode: () => Promise<void>;
  loadModel: (policyPath: string, device?: string, taskInstruction?: string) => Promise<void>;
  unloadModel: () => Promise<void>;
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useDoraStore = create<DoraState>()(subscribeWithSelector((set, get) => ({
  // -- Connection defaults --
  connectionStatus: "disconnected",
  reconnectAttempt: 0,
  _userDisconnected: false,

  // -- Lease defaults --
  leaseHeld: false,
  leaseAcquiring: false,
  leaseId: null,
  leaseHolder: null,

  // -- Recording defaults --
  isRecording: false,
  recordingState: "idle",
  frameCount: 0,
  durationSecs: 0,
  memoryMb: 0,
  encodingProgress: null,
  episodeIndex: 0,
  datasetPath: "",
  recordingError: null,
  cameraRecordingStats: [],

  // -- Teleop defaults --
  teleopEnabled: false,
  leaderConnected: false,
  followerConnected: false,
  trackingError: 0,

  // -- Dynamic hardware defaults --
  availableCameras: [],
  expectedCameras: [],
  bimanual: false,
  arms: [],
  cameraHealth: {},

  // -- Motor health defaults --
  motorHealth: {},
  thermalShutdown: false,

  // -- Control mode defaults --
  controlMode: "teleop",
  modelLoaded: false,

  // -- Inference metrics defaults --
  inferenceMs: 0,
  chunkSize: 0,
  actionsPerSec: 0,
  inferenceMode: "",
  policyName: "",
  loadingStage: "unloaded",
  gpuUtilizationPct: null,
  vramUsedMb: null,
  vramTotalMb: null,
  maxClampDeg: 0,
  inferenceError: null,

  // -- GPU defaults --
  gpuAvailable: false,
  _discardRequested: false,
  _shortEpisodeConfirmPending: false,

  // -- Recording path default (populated by initRecordingPath) --
  defaultRecordingPath: "",

  // -- Pending recording params (shared between panel + shortcuts) --
  pendingDatasetName: null,
  pendingTaskDescription: "",

  // -- Actions --

  initGpuAvailable: async () => {
    try {
      const info = await commands.getGpuInfo();
      set({ gpuAvailable: info.available });
    } catch (error) {
      console.error("Failed to check GPU availability:", error);
    }
  },

  setPendingDatasetName: (name: string | null) => set({ pendingDatasetName: name }),
  setPendingTaskDescription: (desc: string) => set({ pendingTaskDescription: desc }),

  startCurrentRecording: async () => {
    // Lazy import to avoid circular dependency (taskStore imports doraStore)
    const { useTaskStore } = await import("@/stores/taskStore");
    const taskState = useTaskStore.getState();

    // Task-aware: delegate when a task is active
    if (taskState.taskContext) {
      await taskState.startTaskRecording();
      return;
    }

    // Free recording: use pending params from the panel
    const state = get();
    const defaultName = `free-${new Date().toISOString().slice(0, 10)}`;
    const datasetName = sanitizeDatasetName(state.pendingDatasetName ?? defaultName);

    await commands.startRecording({
      datasetPath: datasetName,
      task: state.pendingTaskDescription || "free recording",
      cameras: state.availableCameras.length > 0 ? state.availableCameras : [],
    });
  },

  initRecordingPath: async () => {
    try {
      const path = await commands.getRecordingPath();
      set({ defaultRecordingPath: path });
    } catch (error) {
      console.error("Failed to get recording path:", error);
    }
  },

  updateFromStatus: (payload: DoraStatusPayload) => {
    const prev = get();
    // Clear leaseAcquiring only when lease state actually changes
    // (not on every status broadcast, which would prematurely clear the pending state)
    const leaseChanged =
      payload.lease.held !== prev.leaseHeld ||
      payload.lease.holder !== prev.leaseHolder;

    set({
      // Connection
      connectionStatus: payload.connection,
      reconnectAttempt: payload.reconnect_attempt,
      // Lease
      leaseHeld: payload.lease.held,
      leaseId: payload.lease.lease_id,
      leaseHolder: payload.lease.holder,
      ...(leaseChanged ? { leaseAcquiring: false } : {}),
      // Recording
      isRecording: payload.recording.is_recording,
      recordingState: payload.recording.state,
      frameCount: payload.recording.frame_count,
      durationSecs: payload.recording.duration_secs,
      memoryMb: payload.recording.memory_mb,
      encodingProgress: payload.recording.encoding_progress,
      episodeIndex: payload.recording.episode_index,
      datasetPath: payload.recording.dataset_path,
      recordingError: payload.recording.error ?? null,
      cameraRecordingStats: payload.recording.camera_stats ?? [],
      // Teleop
      teleopEnabled: payload.teleop.enabled,
      leaderConnected: payload.teleop.leader_connected,
      followerConnected: payload.teleop.follower_connected,
      trackingError: payload.teleop.tracking_error,
      // Dynamic hardware
      availableCameras: payload.available_cameras ?? [],
      cameraHealth: payload.camera_health ?? get().cameraHealth,
      bimanual: payload.teleop.bimanual ?? false,
      arms: payload.teleop.arms?.length
        ? payload.teleop.arms
        : get().arms,
      // Motor health
      motorHealth: payload.motor_health ?? get().motorHealth,
      thermalShutdown: payload.thermal_shutdown ?? false,
      // Control mode -- updated from status broadcasts at ~5Hz
      controlMode: (payload.control_mode === "policy" ? "policy" : "teleop") as "teleop" | "policy",
      modelLoaded: payload.model_loaded ?? get().modelLoaded,
      // Inference metrics -- from CombinedStatus.inference dict
      ...(payload.inference ? {
        inferenceMs: payload.inference.inference_ms ?? 0,
        chunkSize: payload.inference.chunk_size ?? 0,
        actionsPerSec: payload.inference.actions_per_sec ?? 0,
        inferenceMode: payload.inference.inference_mode ?? "",
        policyName: payload.inference.policy_name ?? "",
        loadingStage: payload.inference.loading_stage ?? "unloaded",
        gpuUtilizationPct: payload.inference.gpu_utilization_pct ?? null,
        vramUsedMb: payload.inference.vram_used_mb ?? null,
        vramTotalMb: payload.inference.vram_total_mb ?? null,
        maxClampDeg: payload.inference.max_clamp_deg ?? 0,
        inferenceError: payload.inference.error_message ?? null,
      } : {}),
    });
  },

  connect: async (socketPath: string) => {
    set({ _userDisconnected: false });
    try {
      await commands.connect(socketPath);
    } catch (error) {
      console.error("connect failed:", error);
    }
  },

  disconnect: async () => {
    set({ _userDisconnected: true });
    try {
      await commands.disconnect();
    } catch (error) {
      console.error("disconnect failed:", error);
      // IPC task is probably dead — force disconnected state locally
      set({ connectionStatus: "disconnected", reconnectAttempt: 0 });
    }
    // Reset stale lease state immediately (Rust doesn't clear this on disconnect)
    set({
      leaseHeld: false,
      leaseAcquiring: false,
      leaseId: null,
      leaseHolder: null,
    });
  },

  acquireLease: async (clientName?: string) => {
    set({ leaseAcquiring: true });
    try {
      await commands.acquireLease(clientName);
    } catch (error) {
      set({ leaseAcquiring: false });
      throw error;
    }
  },

  releaseLease: async () => {
    set({ leaseAcquiring: false, leaseHeld: false });
    await commands.releaseLease();
  },

  startRecording: async (params: StartRecordingParams) => {
    set({ _discardRequested: false });
    try {
      await commands.startRecording(params);
    } catch (error) {
      console.error("startRecording failed:", error);
      throw error;
    }
  },

  stopRecording: async () => {
    try {
      await commands.stopRecording();
    } catch (error) {
      console.error("stopRecording failed:", error);
      throw error;
    }
  },

  requestStopRecording: async () => {
    const state = get();
    // Only gate short episodes when a task is active
    const { useTaskStore } = await import("@/stores/taskStore");
    if (useTaskStore.getState().taskContext && state.durationSecs < 5) {
      set({ _shortEpisodeConfirmPending: true });
      return;
    }
    await get().stopRecording();
  },

  confirmStopRecording: async () => {
    set({ _shortEpisodeConfirmPending: false });
    await get().stopRecording();
  },

  cancelStopConfirm: () => {
    set({ _shortEpisodeConfirmPending: false });
  },

  discardRecording: async () => {
    set({ _discardRequested: true });
    try {
      await commands.discardRecording();
    } catch (error) {
      set({ _discardRequested: false });
      console.error("discardRecording failed:", error);
      throw error;
    }
  },

  toggleTeleop: async () => {
    try {
      const state = get();
      if (state.teleopEnabled) {
        await commands.disableTeleop();
      } else {
        await commands.enableTeleop();
      }
    } catch (error) {
      console.error("toggleTeleop failed:", error);
      throw error;
    }
  },

  emergencyStop: async () => {
    // E-stop must attempt to work even if IPC is degraded.
    // Swallow errors -- log but do not throw.
    try {
      await commands.emergencyStop();
    } catch (error) {
      console.error("Emergency stop invoke failed -- IPC may be down:", error);
    }
  },

  setControlMode: async (mode: "teleop" | "policy") => {
    try {
      await commands.setControlMode(mode);
      // Optimistic update -- real state comes from status broadcasts
      set({ controlMode: mode });
    } catch (error) {
      console.error("setControlMode failed:", error);
      throw error;
    }
  },

  toggleControlMode: async () => {
    const state = get();
    if (!state.modelLoaded) {
      console.warn("Cannot toggle control mode: no model loaded");
      return;
    }
    const newMode = state.controlMode === "teleop" ? "policy" : "teleop";
    await get().setControlMode(newMode);
  },

  loadModel: async (policyPath: string, device?: string, taskInstruction?: string) => {
    try {
      await commands.loadModel(policyPath, device, taskInstruction);
      // Optimistic update -- real state comes from inference_status broadcasts
      set({ loadingStage: "loading_weights" });
    } catch (error) {
      console.error("loadModel failed:", error);
      throw error;
    }
  },

  unloadModel: async () => {
    try {
      await commands.unloadModel();
      set({
        modelLoaded: false,
        loadingStage: "unloaded",
        inferenceMs: 0,
        actionsPerSec: 0,
        inferenceError: null,
      });
    } catch (error) {
      console.error("unloadModel failed:", error);
      throw error;
    }
  },
})));
