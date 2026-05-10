/**
 * Type-safe Tauri invoke wrappers and TypeScript types for IPC messages.
 *
 * Types mirror the Python IPC protocol (teleop_ipc/ipc_protocol.py).
 * Invoke wrappers correspond to Rust commands registered in generate_handler![].
 */

import { invoke } from "@tauri-apps/api/core";

// ---------------------------------------------------------------------------
// Connection
// ---------------------------------------------------------------------------

export type ConnectionStatus =
  | "disconnected"
  | "connecting"
  | "connected"
  | "reconnecting";

// ---------------------------------------------------------------------------
// Recording (from StatusBroadcast.recording / RecordingInfo)
// ---------------------------------------------------------------------------

export interface CameraRecordingStatsInfo {
  name: string;
  frames_pushed: number;
  frames_written: number;
  frames_dropped: number;
  queue_depth: number;
}

export interface RecordingInfo {
  state: "idle" | "recording" | "finalizing" | "error";
  is_recording: boolean;
  episode_index: number;
  dataset_path: string;
  frame_count: number;
  duration_secs: number;
  memory_mb: number;
  state_count: number;
  action_count: number;
  encoding_progress: number | null;
  error: string | null;
  camera_stats?: CameraRecordingStatsInfo[];
}

// ---------------------------------------------------------------------------
// Teleop (from StatusBroadcast.teleop / TeleopInfo)
// ---------------------------------------------------------------------------

export interface ArmInfo {
  name: string;
  leader_connected: boolean;
  follower_connected: boolean;
  tracking_error: number;
}

export interface TeleopInfo {
  enabled: boolean;
  leader_connected: boolean;
  follower_connected: boolean;
  tracking_error: number;
  bimanual: boolean;
  arms: ArmInfo[];
}

// ---------------------------------------------------------------------------
// Lease
// ---------------------------------------------------------------------------

export interface LeaseInfo {
  held: boolean;
  lease_id: string | null;
  holder: string | null;
}

// ---------------------------------------------------------------------------
// Camera (from CameraFramesBroadcast.frames[] / CameraFrameItem)
// ---------------------------------------------------------------------------

export interface CameraFrame {
  camera: string;
  image: string; // data:image/jpeg;base64,...
  width: number;
  height: number;
  fps: number;
}

// ---------------------------------------------------------------------------
// Dora status event payload (Rust emits this via Tauri events)
// ---------------------------------------------------------------------------

export interface CameraHealthStatus {
  camera: string;
  state: "streaming" | "reconnecting" | "dormant";
  error: string | null;
  /** Actionable hint (e.g. USB bandwidth troubleshooting) */
  hint: string | null;
  reconnect_attempt: number;
  frames_published: number;
}

// ---------------------------------------------------------------------------
// Motor health (from CombinedStatus.motor_health via control_node)
// ---------------------------------------------------------------------------

export interface MotorJointHealth {
  temp_mos: number[];
  temp_rotor: number[];
  error_codes: number[];
  error_messages: string[];
  gripper_clogged: boolean;
  max_temp: number;
  thermal_shutdown?: boolean;
}

/** Keyed by arm role: "leader"/"follower" or "leader_left"/"follower_right" */
export type MotorHealthMap = Record<string, MotorJointHealth>;

// ---------------------------------------------------------------------------
// Dora status event payload (Rust emits this via Tauri events)
// ---------------------------------------------------------------------------

export interface DoraStatusPayload {
  connection: ConnectionStatus;
  reconnect_attempt: number;
  lease: LeaseInfo;
  recording: RecordingInfo;
  teleop: TeleopInfo;
  available_cameras: string[];
  control_mode: string;
  model_loaded: boolean;
  inference?: InferenceMetrics;
  camera_health?: Record<string, CameraHealthStatus>;
  motor_health?: MotorHealthMap;
  thermal_shutdown?: boolean;
}

// ---------------------------------------------------------------------------
// Inference metrics (from CombinedStatus.inference dict via control_node)
// ---------------------------------------------------------------------------

export interface InferenceMetrics {
  inference_ms: number;
  chunk_size: number;
  actions_per_sec: number;
  inference_mode: string;
  policy_name: string;
  model_loaded: boolean;
  loading_stage: string;
  gpu_utilization_pct?: number;
  vram_used_mb?: number;
  vram_total_mb?: number;
  max_clamp_deg?: number;
  error_message?: string | null;
}

// ---------------------------------------------------------------------------
// GPU info (from Rust GpuStaticInfo / GpuLiveStats in gpu_detect.rs)
// ---------------------------------------------------------------------------

export interface GpuStaticInfo {
  available: boolean;
  name: string;
  uuid: string;
  vram_total_mb: number;
  cuda_compute_major: number;
  cuda_compute_minor: number;
  driver_version: string;
  cuda_version: string;
}

export interface GpuLiveStats {
  vram_used_mb: number;
  vram_free_mb: number;
  utilization_gpu_pct: number;
  utilization_mem_pct: number;
  temperature_c: number;
}

// ---------------------------------------------------------------------------
// Disk status (from get_disk_usage command)
// ---------------------------------------------------------------------------

export interface DiskStatus {
  total_bytes: number;
  available_bytes: number;
  used_percent: number;
  warning: boolean; // >= 90%
  critical: boolean; // >= 95%
}

// ---------------------------------------------------------------------------
// Upload queue (from Rust UploadQueueItem / s3_pusher::UploadProgress)
// ---------------------------------------------------------------------------

export interface UploadQueueItem {
  id: string;
  episode_id: string;
  collection_id: string;
  /** Absolute local path to the dataset directory. */
  dataset_root: string;
  /** Episode number within the dataset. */
  episode_index: number;
  s3_bucket: string;
  /** Logical dataset name used as S3 key prefix. */
  s3_prefix: string;
  status: "pending" | "in_progress" | "completed" | "failed";
  total_bytes: number;
  transferred_bytes: number;
  manifest: string | null;
  upload_id: string | null;
  attempt_count: number;
  created_at: string;
  last_attempt_at: string | null;
  error_message: string | null;
}

export interface UploadProgressEvent {
  episode_id: string;
  file_name: string;
  bytes_transferred: number;
  total_bytes: number;
  files_completed: number;
  total_files: number;
  transfer_speed_bps: number;
}

export interface DeletionEvent {
  episode_index: number;
  s3_prefix: string;
  status: "completed" | "failed";
  objects_deleted: number;
  error: string | null;
}

export interface UploadErrorEvent {
  episode_id: string;
  episode_index: number;
  error_message: string;
  error_category: "connection" | "auth" | "bucket" | "timeout" | "file_not_found" | "unknown";
  s3_endpoint: string;
  s3_bucket: string;
  attempt_count: number;
}

// ---------------------------------------------------------------------------
// Episode record (from Rust EpisodeRecord, in-memory tracking)
// ---------------------------------------------------------------------------

export interface EpisodeRecord {
  id: string;
  collection_id: string;
  episode_index: number;
  dataset_path: string;
  duration_secs: number;
  frame_count: number;
  status: string;
  upload_status: string;
  created_at: string;
  station_id: string | null;
}

// ---------------------------------------------------------------------------
// Start recording params
// ---------------------------------------------------------------------------

export interface StartRecordingParams {
  datasetPath: string;
  task: string;
  cameras: string[];
  episodeIndex?: number;
}

// ---------------------------------------------------------------------------
// Auth state (from Rust AuthStateSnapshot, serde(tag = "status"))
// ---------------------------------------------------------------------------

export type AuthStateSnapshot =
  | { status: "unregistered" }
  | { status: "pending"; station_id: string; station_name: string; fingerprint: string }
  | { status: "registered"; station_id: string; station_name: string; fingerprint: string }
  | {
      status: "active";
      station_id: string;
      station_name: string;
      fingerprint: string;
      operator_id: string;
      operator_name: string;
      operator_email: string;
    };

// ---------------------------------------------------------------------------
// Collection (from Rust CollectionResponse)
// ---------------------------------------------------------------------------

export interface CollectionResponse {
  id: string;
  task_id: string;
  name: string | null;
  status: string;
  target_episodes: number;
  completed_episodes: number;
  target_trials: number | null;
  completed_trials: number | null;
  assigned_operator_id: string | null;
  assigned_station_id: string | null;
  dataset_name: string | null;
  priority: number;
  due_date: string | null;
}

// ---------------------------------------------------------------------------
// Task (from Rust TaskResponse)
// ---------------------------------------------------------------------------

export interface TaskResponse {
  id: string;
  name: string;
  description: string | null;
  task_type: string;
  objects_list: string[] | null;
  expected_action_sequence: string[] | null;
  setup_notes: string | null;
  robot_config: unknown | null;
  created_by: string | null;
  eval_criteria: Record<string, unknown> | null;
  model_id: string | null;
  demo_video_url: string | null;
}

// ---------------------------------------------------------------------------
// Task context (from Rust TaskContext)
// ---------------------------------------------------------------------------

export interface TaskContext {
  collection_id: string;
  task_id: string;
  dataset_name: string;
  task_description: string;
  target_episodes: number;
  completed_episodes: number;
  cameras: string[];
  setup_notes: string | null;
  objects_list: string[] | null;
  expected_action_sequence: string[] | null;
  task_type: string;
  model_id: string | null;
  eval_criteria: Record<string, unknown> | null;
  target_trials: number | null;
  completed_trials: number | null;
  use_pyrealsense: boolean;
}

// ---------------------------------------------------------------------------
// API connectivity (from Rust ApiConnectivity)
// ---------------------------------------------------------------------------

export interface ApiConnectivity {
  online: boolean;
  consecutive_failures: number;
  last_success_at: string | null;
}

// ---------------------------------------------------------------------------
// Cached operator (from Rust CachedOperator, for operator picker UI)
// ---------------------------------------------------------------------------

export interface CachedOperator {
  operator_id: string;
  operator_name: string;
  operator_email: string;
  last_used_at: string;
}

// ---------------------------------------------------------------------------
// Command error (from Rust CommandError)
// ---------------------------------------------------------------------------

export interface CommandError {
  code: string;
  message: string;
}

// ---------------------------------------------------------------------------
// Trial (from Rust TrialResponse)
// ---------------------------------------------------------------------------

export interface TrialResponse {
  id: string;
  collection_id: string | null;
  episode_id: string | null;
  station_id: string | null;
  operator_id: string | null;
  model_id: string | null;
  trial_index: number;
  result: string | null;
  duration_secs: number | null;
  metrics: Record<string, unknown> | null;
  progress: number | null;
  intervention_count: number | null;
  intervention_events: Record<string, unknown> | null;
  notes: string | null;
}

// ---------------------------------------------------------------------------
// Storage config (from Rust StorageConfig / get_storage_config)
// ---------------------------------------------------------------------------

export interface StorageConfigResponse {
  endpoint: string;
  access_key: string;
  secret_key_masked: string;
  bucket: string;
  region: string;
  /** Optional API URL parsed from TELEOP_API_URL */
  api_url: string | null;
  /** "persisted" if loaded from storage/config.json, "env" if from env vars */
  source: "persisted" | "env";
}

export interface StorageTestResult {
  success: boolean;
  message: string;
}

// ---------------------------------------------------------------------------
// Facility Discovery
// ---------------------------------------------------------------------------

export interface DiscoveredFacility {
  facility_id: string;
  facility_name: string;
  api_url: string;
  version: string;
}

export interface FacilityInfo {
  facility_id: string;
  facility_name: string;
  version: string;
  minio_endpoint: string;
  bucket: string;
  region: string;
}

export interface EnrollmentResult {
  station_id: string;
  minio_endpoint: string;
  access_key: string;
  secret_key: string;
  bucket: string;
  region: string;
  credential_expires_at: string;
  facility_id: string;
  facility_name: string;
}

export interface CredentialRefreshResult {
  access_key: string;
  secret_key: string;
  credential_expires_at: string;
}

export interface FacilityStatus {
  enrolled: boolean;
  facility_id?: string;
  facility_name?: string;
  station_id?: string;
  api_url?: string;
  credential_expires_at?: string;
}

// ---------------------------------------------------------------------------
// QC Summary (from Rust QcTaskSummary)
// ---------------------------------------------------------------------------

export interface QcTaskSummary {
  task_id: string;
  task_name: string;
  task_description: string | null;
  total_episodes: number;
  pending_count: number;
  flagged_count: number;
  needs_review_count: number;
  approved_count: number;
  rejected_count: number;
  human_reviewed: number;
  pass_rate: number | null;
  needs_attention: number;
}

// ---------------------------------------------------------------------------
// Type-safe invoke wrappers
// ---------------------------------------------------------------------------

export const commands = {
  // Connection
  connect: (socketPath: string) =>
    invoke<void>("connect_dora", { socketPath }),
  disconnect: () => invoke<void>("disconnect_dora"),
  getStatus: () => invoke<DoraStatusPayload>("get_dora_status"),

  // Lease
  acquireLease: (clientName?: string) =>
    invoke<void>("acquire_lease", { clientName }),
  releaseLease: () => invoke<void>("release_lease"),

  // Teleop
  enableTeleop: () => invoke<void>("enable_teleop"),
  disableTeleop: () => invoke<void>("disable_teleop"),
  emergencyStop: () => invoke<void>("emergency_stop"),

  // Control mode
  setControlMode: (mode: "teleop" | "policy") =>
    invoke<void>("set_control_mode", { mode }),

  // Inference model
  loadModel: (policyPath: string, device?: string, taskInstruction?: string) =>
    invoke<void>("load_model", {
      policyPath,
      device: device ?? null,
      taskInstruction: taskInstruction ?? null,
    }),
  unloadModel: () => invoke<void>("unload_model"),

  // Recording
  startRecording: (params: StartRecordingParams) =>
    invoke<void>("start_recording", { ...params }),
  stopRecording: () => invoke<void>("stop_recording"),
  discardRecording: () => invoke<void>("discard_recording"),

  // Camera
  getCameraFrames: () => invoke<CameraFrame[]>("get_camera_frames"),
  getPreviewFrames: () => invoke<CameraFrame[]>("get_preview_frames"),

  // System
  getRecordingPath: () => invoke<string>("get_recording_path"),
  getEpisodeThumbnail: (datasetPath: string, episodeIndex: number) =>
    invoke<string | null>("get_episode_thumbnail", { datasetPath, episodeIndex }),
  getDiskUsage: (recordingPath: string) =>
    invoke<DiskStatus>("get_disk_usage", { recordingPath }),

  // GPU
  getGpuInfo: () => invoke<GpuStaticInfo>("get_gpu_info"),
  getGpuLiveStats: () => invoke<GpuLiveStats | null>("get_gpu_live_stats"),

  // Task queue
  fetchCollections: () =>
    invoke<{ data: CollectionResponse[]; from_cache: boolean }>("fetch_collections"),
  getQcTaskSummary: () =>
    invoke<QcTaskSummary[]>("get_qc_task_summary"),
  completeCollection: (collectionId: string) =>
    invoke<unknown>("complete_collection", { collectionId }),
  resumeCollection: (collectionId: string) =>
    invoke<unknown>("resume_collection", { collectionId }),
  getTaskDetails: (taskId: string) =>
    invoke<TaskResponse>("get_task_details", { taskId }),
  selectTask: (params: {
    collectionId: string;
    taskId: string;
    datasetName: string;
    taskDescription: string;
    targetEpisodes: number;
    cameras: string[];
    setupNotes?: string;
    objectsList?: string[];
    expectedActionSequence?: string[];
    taskType?: string;
    modelId?: string;
    evalCriteria?: Record<string, unknown>;
    targetTrials?: number;
    completedTrials?: number;
    usePyrealsense?: boolean;
  }) => invoke<void>("select_task", params),
  clearTaskContext: () => invoke<void>("clear_task_context"),
  getTaskContext: () => invoke<TaskContext | null>("get_task_context"),
  setUsePyrealsense: (enabled: boolean) =>
    invoke<void>("set_use_pyrealsense", { enabled }),

  // Episode lifecycle
  finalizeEpisode: (params: {
    episodeIndex: number;
    collectionId: string;
    datasetPath: string;
    durationSecs: number;
    frameCount: number;
  }) => invoke<EpisodeRecord>("finalize_episode", params),
  deleteEpisode: (episodeId: string) =>
    invoke<void>("delete_episode", { episodeId }),
  restoreEpisode: (trashPath: string) =>
    invoke<EpisodeRecord>("restore_episode", { trashPath }),
  listLocalEpisodes: (collectionId?: string) =>
    invoke<EpisodeRecord[]>("list_local_episodes", { collectionId }),
  getEffectiveEpisodeCount: (collectionId: string, serverCount: number) =>
    invoke<number>("get_effective_episode_count", { collectionId, serverCount }),
  listCollectionEpisodes: (collectionId?: string) =>
    invoke<EpisodeRecord[]>("list_collection_episodes", { collectionId }),

  // Trial commands
  createTrial: (params: {
    collectionId: string;
    modelId: string;
    trialIndex: number;
  }) => invoke<TrialResponse>("create_trial", params),
  updateTrial: (params: {
    trialId: string;
    result?: string;
    durationSecs?: number;
    metrics?: Record<string, unknown>;
    progress?: number;
    interventionCount?: number;
    interventionEvents?: Record<string, unknown>;
    notes?: string;
    episodeId?: string;
  }) => invoke<TrialResponse>("update_trial", params),

  // Upload queue
  getUploadQueue: () =>
    invoke<UploadQueueItem[]>("get_upload_queue"),
  getUploadQueueDepth: () =>
    invoke<number>("get_upload_queue_depth"),
  queueEpisodeUpload: (params: {
    episodeId: string;
    collectionId: string;
    datasetRoot: string;
    datasetPath: string;
    episodeIndex: number;
    s3Bucket: string;
  }) => invoke<void>("queue_episode_upload", params),
  cancelUpload: (uploadId: string) =>
    invoke<void>("cancel_upload", { uploadId }),
  retryFailedUploads: () =>
    invoke<number>("retry_failed_uploads"),
  uploadDatasetMeta: (params: { datasetPath: string }) =>
    invoke<void>("upload_dataset_meta", params),
  getPendingSyncCount: () =>
    invoke<number>("get_pending_sync_count"),

  // Connectivity
  getConnectivity: () =>
    invoke<ApiConnectivity>("get_connectivity"),

  // Auth
  initializeAuth: () =>
    invoke<AuthStateSnapshot>("initialize_auth"),
  generateIdentity: (apiUrl: string, stationName: string) =>
    invoke<AuthStateSnapshot>("generate_identity", { apiUrl, stationName }),
  checkApprovalStatus: () =>
    invoke<AuthStateSnapshot>("check_approval_status"),
  operatorLogin: (email: string, password: string) =>
    invoke<AuthStateSnapshot>("operator_login", { email, password }),
  operatorLogout: () =>
    invoke<AuthStateSnapshot>("operator_logout"),
  getAuthState: () =>
    invoke<AuthStateSnapshot>("get_auth_state"),

  // Multi-operator auth
  getCachedOperators: () =>
    invoke<CachedOperator[]>("get_cached_operators"),
  removeCachedOperator: (operatorId: string) =>
    invoke<void>("remove_cached_operator", { operatorId }),
  switchOperator: (operatorId: string) =>
    invoke<AuthStateSnapshot>("switch_operator", { operatorId }),

  // Server config
  getEnvApiUrl: () =>
    invoke<string | null>("get_env_api_url"),
  getConfiguredApiUrl: () =>
    invoke<string | null>("get_configured_api_url"),
  updateApiUrl: (newUrl: string) =>
    invoke<void>("update_api_url", { newUrl }),

  // Storage config
  getStorageConfig: () =>
    invoke<StorageConfigResponse>("get_storage_config"),
  updateStorageConfig: (params: {
    endpoint: string;
    accessKey: string;
    secretKey: string;
    bucket: string;
    region: string;
    apiUrl?: string;
  }) => invoke<void>("update_storage_config", params),
  testStorageConnection: (params: {
    endpoint: string;
    accessKey: string;
    secretKey: string;
    bucket: string;
    region: string;
  }) => invoke<StorageTestResult>("test_storage_connection", params),

  testPersistedStorage: () =>
    invoke<StorageTestResult>("test_persisted_storage"),

  provisionStorage: () =>
    invoke<{ endpoint: string; bucket: string; region: string }>("provision_storage"),

  // Facility discovery & enrollment
  discoverFacility: () =>
    invoke<DiscoveredFacility[]>("discover_facility"),
  getFacilityInfo: (apiUrl: string) =>
    invoke<FacilityInfo>("get_facility_info", { apiUrl }),
  enrollStation: (params: {
    apiUrl: string;
    enrollmentToken: string;
    stationName: string;
    stationType: string;
  }) => invoke<EnrollmentResult>("enroll_station", params),
  refreshCredentials: () =>
    invoke<CredentialRefreshResult>("refresh_credentials"),
  getFacilityStatus: () =>
    invoke<FacilityStatus>("get_facility_status"),
  clearFacilityConfig: () =>
    invoke<void>("clear_facility_config"),

  // Hardware discovery & setup
  scanHardware: () => invoke<HardwareProfile>("scan_hardware"),
  scanSingleCamera: (devicePath: string) =>
    invoke<HardwareProfile>("scan_single_camera", { devicePath }),
  refreshHardwareState: () => invoke<HardwareProfile>("refresh_hardware_state"),
  enableCanInterface: (interfaceName: string, bitrate: number) =>
    invoke<void>("enable_can_interface", { interfaceName, bitrate }),
  enableCanBatch: (interfaces: string[], bitrate: number) =>
    invoke<[string, string | null][]>("enable_can_batch", { interfaces, bitrate }),
  resetCanUsb: () => invoke<HardwareProfile>("reset_can_usb"),
  setCanRoleOverride: (interfaceName: string, role: string) =>
    invoke<HardwareProfile>("set_can_role_override", { interfaceName, role }),
  confirmArmType: () => invoke<void>("confirm_arm_type"),
  setGripperType: (side: string, gripperType: string) =>
    invoke<void>("set_gripper_type", { side, gripperType }),
  setArmPlatform: (platform: string) =>
    invoke<void>("set_arm_platform", { platform }),
  validateCameraAssignments: () => invoke<string[]>("validate_camera_assignments"),
  assignCameraRole: (role: string, deviceId: string) =>
    invoke<void>("assign_camera_role", { role, deviceId }),
  unassignCameraRole: (role: string) =>
    invoke<void>("unassign_camera_role", { role }),
  setCameraAssignment: (deviceId: string, role?: string) =>
    invoke<void>("set_camera_assignment", { deviceId, role }),
  saveCameraSettings: (deviceId: string, settings: CameraSettings) =>
    invoke<void>("save_camera_settings", { deviceId, settings }),
  installUdevRules: () => invoke<void>("install_udev_rules"),
  getHardwareProfile: () => invoke<HardwareProfile>("get_hardware_profile"),
  markSetupComplete: () => invoke<void>("mark_setup_complete"),
  syncHardwareToApi: () => invoke<void>("sync_hardware_to_api"),

  // CAN diagnostics
  diagnoseCanInterface: (name: string) =>
    invoke<CanDiagnostics>("diagnose_can_interface", { name }),

  // Camera preview (live preview in hardware setup)
  startCameraPreview: (devicePath: string) =>
    invoke<void>("start_camera_preview", { devicePath }),
  stopCameraPreview: (devicePath: string) =>
    invoke<void>("stop_camera_preview", { devicePath }),
  stopAllCameraPreviews: () => invoke<void>("stop_all_camera_previews"),

  // Trigger squeeze detection (pure Rust)
  listenTriggerSqueeze: (interfaceName: string, timeout: number) =>
    invoke<boolean>("listen_trigger_squeeze", { interface: interfaceName, timeout }),

  // Bimanual arm identification
  identifyBimanualLeaders: (leaderInterfaces: string[], timeout: number) =>
    invoke<string | null>("identify_bimanual_leaders", { leaderInterfaces, timeout }),
  identifyBimanualFollowers: (followerInterfaces: string[], timeout: number) =>
    invoke<string | null>("identify_bimanual_followers", { followerInterfaces, timeout }),

  // Setup wizard
  runSetupWizard: () => invoke<SetupWizardResult>("run_setup_wizard"),

  // Node list (from session YAML)
  getNodeList: () => invoke<string[]>("get_node_list"),

  // Quick setup (one-click auto-detect + assign + enable)
  quickSetup: () => invoke<HardwareProfile>("quick_setup"),
  checkHardwareUnchanged: () => invoke<boolean>("check_hardware_unchanged"),
} as const;

// ---------------------------------------------------------------------------
// Hardware discovery types
// ---------------------------------------------------------------------------

export interface CanInterfaceInfo {
  name: string;
  state: string; // "up" | "down" | "unknown"
  bitrate: number | null;
  arm_role: string | null; // "left" | "right" | "single"
  device_role: string | null; // "leader" | "follower"
  usb_port_path: string | null; // stable USB port path (e.g. "1-3.2")
  diagnostics: CanDiagnostics | null;
}

export interface MotorProbeResult {
  motor_id: number;
  responded: boolean;
  motor_type: string; // "DM4340" (1-3) or "DM4310" (4-6/7)
}

export interface CanDiagnostics {
  interface: string;
  motors: MotorProbeResult[];
  has_gripper_motor: boolean;
  has_encoder: boolean;
  encoder_firmware: string | null;
  inferred_role: string | null; // "leader" | "follower"
  bus_state: string; // "ERROR-ACTIVE" | "ERROR-PASSIVE" | "BUS-OFF" | "STOPPED"
  tx_errors: number;
  rx_errors: number;
  diagnostic_hints: string[];
}

export interface CameraInfo {
  device_path: string;
  device_id: string;
  name: string;
  serial: string | null;
  usb_port_path: string;
  vendor_id: string;
  product_id: string;
  max_width: number;
  max_height: number;
  max_fps: number;
  grab_test_passed: boolean;
  has_displayable_format: boolean;
  realsense_serial: string | null;
}

export interface CameraSettings {
  width: number;
  height: number;
  fps: number;
  exposure: number | null;
  white_balance: number | null;
  auto_exposure: boolean;
  auto_white_balance: boolean;
}

export interface HardwareProfile {
  can_interfaces: CanInterfaceInfo[];
  cameras: CameraInfo[];
  camera_assignments: Record<string, string>; // role -> device_id
  camera_settings: Record<string, CameraSettings>; // device_id -> settings
  inferred_robot_type: string | null;
  arm_platform: string | null; // "so100" | "koch_v1_1" | "viperx300s" | "franka" | "custom" | etc.
  arm_type_confirmed: boolean;
  setup_complete: boolean;
  last_scan: string | null;
  gripper_type_left: string | null;
  gripper_type_right: string | null;
  can_role_overrides: Record<string, string>;
  arm_identifications: ArmIdentification[];
}

export interface ArmIdentification {
  usb_port_path: string;
  device_role: string;
  arm_role: string;
  can_interface: string;
}

// ---------------------------------------------------------------------------
// Setup wizard types
// ---------------------------------------------------------------------------

export interface SuggestedCameraRole {
  role: string;
  device_id: string | null;
  display_name: string;
}

export interface SetupWizardResult {
  profile: HardwareProfile;
  needs_trigger: boolean;
  leader_interfaces: string[];
  needs_gripper: boolean;
  follower_interfaces: string[];
  suggested_camera_roles: SuggestedCameraRole[];
  diagnostics: [string, CanDiagnostics][];
}

// ---------------------------------------------------------------------------
// Default camera roles by robot type
// ---------------------------------------------------------------------------

/** Default camera roles by inferred robot type when no task is selected. */
export const DEFAULT_CAMERA_ROLES: Record<string, string[]> = {
  bimanual: ["cam_left_wrist", "cam_right_wrist", "cam_env1"],
  single_arm: ["cam_wrist", "cam_env1"],
};

export const FALLBACK_CAMERA_ROLES: string[] = ["cam_wrist", "cam_env1"];

/**
 * Return the active camera roles for the current context.
 * Priority: task-specified cameras > robot-type defaults > fallback.
 * Mirrors `HardwareProfile::active_camera_roles()` on the Rust side.
 */
export function getActiveCameraRoles(
  inferredRobotType: string | null,
  taskCameras: string[] | undefined | null,
): string[] {
  if (taskCameras && taskCameras.length > 0) {
    return taskCameras;
  }
  return DEFAULT_CAMERA_ROLES[inferredRobotType ?? ""] ?? FALLBACK_CAMERA_ROLES;
}

// ---------------------------------------------------------------------------
// Camera role display names
// ---------------------------------------------------------------------------

export const CAMERA_ROLE_DISPLAY: Record<string, string> = {
  cam_left_wrist: "Left Wrist Camera",
  cam_right_wrist: "Right Wrist Camera",
  cam_wrist: "Wrist Camera",
  cam_high: "High Camera",
  cam_low: "Low Camera",
  cam_env1: "Environment Camera",
  cam_top: "Top Camera",
  cam_front: "Front Camera",
};

/** Get a human-readable display name for a camera role. */
export function cameraRoleDisplayName(role: string): string {
  return CAMERA_ROLE_DISPLAY[role] ?? role;
}

// ---------------------------------------------------------------------------
// Event name constants for Tauri events emitted by Rust
// ---------------------------------------------------------------------------

export const EVENTS = {
  DORA_STATUS: "dora:status",
  CAMERA_UPDATE: "dora:camera_update",
  CONNECTION_PROGRESS: "dora:connection_progress",
  UPLOAD_PROGRESS: "upload:progress",
  UPLOAD_ERROR: "upload:error",
  DELETION_COMPLETE: "deletion:complete",
  CONNECTIVITY_CHANGED: "connectivity:changed",
  SYNC_DRAINED: "sync:drained",
  // Hardware discovery events
  HARDWARE_HOTPLUG: "hardware:hotplug",
  CAMERA_FRAME_PREFIX: "hardware:camera-frame:",
  CAMERA_PREVIEW_ERROR_PREFIX: "hardware:camera-preview-error:",
  PREVIEW_UPDATE: "hardware:preview_update",
} as const;
