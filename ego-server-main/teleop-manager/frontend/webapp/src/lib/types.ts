// TypeScript types matching API models

// ---- Enums / Union types ----

export type UserRole = "manager" | "operator" | "admin" | "annotator";
export type UserApprovalStatus = "pending" | "approved" | "rejected";

export type StationType = "single_arm" | "bimanual" | "teleop";
export type StationStatus = "offline" | "idle" | "active" | "recording" | "error";
export type StationApprovalStatus = "pending" | "approved" | "rejected";

export type CollectionStatus =
  | "draft"
  | "assigned"
  | "in_progress"
  | "paused"
  | "completed"
  | "cancelled";

export type EpisodeStatus =
  | "recording"
  | "finalizing"
  | "completed"
  | "discarded"
  | "flagged";

export type UploadStatus =
  | "pending"
  | "uploading"
  | "completed"
  | "failed"
  | "verified";

export type QcStatus =
  | "pending"
  | "needs_review"
  | "flagged"
  | "rejected"
  | "approved"
  | "discarded";

export type TaskType = "data_collection" | "model_eval" | "dagger" | "qc_review";

export type ModelType = "openpi" | "xvla" | "smolvla";
export type CheckpointSource = "minio" | "huggingface";

// ---- State machine transitions ----

export const COLLECTION_TRANSITIONS: Record<CollectionStatus, readonly CollectionStatus[]> = {
  draft: ["assigned", "cancelled"],
  assigned: ["in_progress", "cancelled"],
  in_progress: ["paused", "completed", "cancelled"],
  paused: ["in_progress", "cancelled"],
  completed: ["in_progress"],
  cancelled: [],
} as const;

export const UPLOAD_TRANSITIONS: Record<UploadStatus, readonly UploadStatus[]> = {
  pending: ["uploading", "failed"],
  uploading: ["completed", "failed"],
  completed: ["verified"],
  failed: ["pending"],
  verified: [],
} as const;

export const QC_TRANSITIONS: Record<QcStatus, readonly QcStatus[]> = {
  pending: ["needs_review", "flagged", "discarded"],
  needs_review: ["approved", "rejected", "discarded"],
  flagged: ["approved", "rejected", "discarded"],
  rejected: ["approved", "needs_review", "discarded"],
  approved: ["rejected", "needs_review", "discarded"],
  discarded: [],
} as const;

// ---- Entity interfaces ----

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  is_active: boolean;
  approval_status: UserApprovalStatus;
  created_at: string;
}

export interface Invitation {
  id: string;
  email: string;
  role: string;
  invited_by: string;
  expires_at: string;
  accepted_at: string | null;
  created_at: string;
}

export interface StationRecordingStatus {
  state: string;           // "idle" | "recording" | "finalizing" | "error"
  is_recording: boolean;
  episode_index: number;
  frame_count: number;
  duration_secs: number;
}

export interface StationGpuLiveStats {
  vram_used_mb: number;
  vram_free_mb: number;
  gpu_utilization_pct: number;
  memory_utilization_pct: number;
  temperature_c: number;
}

export interface ConnectedCanInterface {
  name: string;
  state: string;
  device_role: string | null;
  arm_role: string | null;
}

export interface ConnectedCamera {
  name: string;
  device_id: string;
  assigned_role: string | null;
}

export interface ConnectedHardware {
  can_interfaces: ConnectedCanInterface[];
  cameras: ConnectedCamera[];
}

export interface StationOperator {
  id: string;
  name: string;
  email: string;
}

export interface StationTaskContext {
  task_id: string;
  collection_id: string;
  dataset_name: string;
  task_description: string;
  task_type: string;
  target_episodes: number;
  completed_episodes: number;
}

export interface StationDoraSession {
  state: "idle" | "starting" | "running" | "stopping" | "crashed";
  name?: string;
  started_at?: string;
  session_id?: string;
  step?: string;
  error?: string;
}

export interface Station {
  id: string;
  name: string;
  description: string | null;
  station_type: StationType;
  hardware_config: Record<string, unknown> | null;
  gpu_info: Record<string, unknown> | null;
  status: StationStatus;
  approval_status: StationApprovalStatus;
  last_heartbeat: string | null;
  current_operator_id: string | null;
  facility_id: string | null;
  ip_address: string | null;
  public_key_ed25519: string | null;
  hardware_fingerprint: string | null;
  is_archived: boolean;
  registered_at: string | null;
  created_at: string;
  // Live operational data from heartbeats
  recording_status: StationRecordingStatus | null;
  upload_queue_depth: number | null;
  gpu_live_stats: StationGpuLiveStats | null;
  connected_hardware: ConnectedHardware | null;
  current_operator: StationOperator | null;
  current_task_context: StationTaskContext | null;
  app_version: string | null;
  dora_session: StationDoraSession | null;
}

export interface Facility {
  id: string;
  name: string;
  tailscale_ip: string | null;
  minio_internal_endpoint: string;
  minio_external_endpoint: string;
  minio_access_key: string;
  minio_secret_key: string;
  minio_bucket: string;
  minio_region: string;
  station_count: number;
  created_at: string;
  updated_at: string;
}

export interface StationEvent {
  id: string;
  station_id: string;
  operator_id: string | null;
  event_type: string;
  payload: Record<string, unknown> | null;
  created_at: string;
}

export interface Task {
  id: string;
  name: string;
  description: string | null;
  task_type: TaskType;
  objects_list: string[] | null;
  expected_action_sequence: string[] | null;
  setup_notes: string | null;
  robot_config: Record<string, unknown> | null;
  qc_config: {
    source_task_ids: string[];
    source_collection_ids?: string[];
    qc_filter: "unreviewed" | "flagged_only" | "all";
  } | null;
  model_id: string | null;
  eval_criteria: Record<string, unknown> | null;
  intervention_conditions: Record<string, unknown> | null;
  is_archived: boolean;
  created_by: string | null;
  created_at: string;
}

export interface Collection {
  id: string;
  task_id: string;
  name: string | null;
  status: CollectionStatus;
  target_episodes: number;
  completed_episodes: number;
  target_trials: number | null;
  completed_trials: number | null;
  assigned_operator_id: string | null;
  assigned_operator_ids: string[];
  assigned_station_id: string | null;
  dataset_name: string | null;
  priority: number;
  is_archived: boolean;
  due_date: string | null;
  created_at: string;
}

export interface Episode {
  id: string;
  collection_id: string;
  station_id: string | null;
  operator_id: string | null;
  episode_index: number;
  status: EpisodeStatus;
  frame_count: number;
  duration_secs: number;
  task_description: string | null;
  dataset_path: string | null;
  camera_config: Array<Record<string, unknown>> | null;
  quality_score: number | null;
  created_at: string;
}

export interface Upload {
  id: string;
  episode_id: string;
  station_id: string | null;
  status: UploadStatus;
  total_bytes: number | null;
  transferred_bytes: number | null;
  transfer_speed_bps: number | null;
  attempt_count: number;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface QcResult {
  id: string;
  episode_id: string;
  status: QcStatus;
  manifest_verified: boolean | null;
  hz_variance: number | null;
  dropped_frames: number | null;
  alignment_score: number | null;
  frozen_frame_count: number | null;
  // V2 metrics
  mean_jerk: number | null;
  max_jerk: number | null;
  mean_action_norm: number | null;
  max_action_norm: number | null;
  idle_frame_count: number | null;
  duration_zscore: number | null;
  start_state: number[] | null;
  end_state: number[] | null;
  video_frame_aligned: boolean | null;
  video_frame_count: number | null;
  parquet_frame_count: number | null;
  proxy_video_key: string | null;
  reviewer_id: string | null;
  notes: string | null;
  auto_checked_at: string | null;
  reviewed_at: string | null;
  created_at: string;
  // Context fields (from enriched /queue)
  collection_id: string | null;
  collection_name: string | null;
  task_id: string | null;
  task_name: string | null;
  episode_index: number | null;
  duration_secs: number | null;
  camera_config: Array<Record<string, unknown>> | null;
}

export interface QcMetricStats {
  mean: number | null;
  std: number | null;
  min: number | null;
  max: number | null;
  p5: number | null;
  p95: number | null;
  count: number;
}

export interface QcCollectionStats {
  collection_id: string;
  episode_count: number;
  hz_variance: QcMetricStats | null;
  alignment_score: QcMetricStats | null;
  dropped_frames: QcMetricStats | null;
  frozen_frame_count: QcMetricStats | null;
  mean_jerk: QcMetricStats | null;
  max_jerk: QcMetricStats | null;
  mean_action_norm: QcMetricStats | null;
  max_action_norm: QcMetricStats | null;
  idle_frame_count: QcMetricStats | null;
  duration_secs: QcMetricStats | null;
  mean_start_state: number[] | null;
  mean_end_state: number[] | null;
}

export interface QcAssignment {
  id: string;
  collection_id: string;
  collection_name: string | null;
  task_id: string | null;
  task_name: string | null;
  qc_result_id: string;
  reviewer_id: string;
  status: "pending" | "reviewed";
  assigned_at: string;
  reviewed_at: string | null;
  episode_id: string | null;
  episode_index: number | null;
  qc_status: string | null;
}

export interface TaskReviewer {
  id: string;
  display_name: string;
  email: string;
  assigned_count: number;
  reviewed_count: number;
}

export interface QcDistributeResponse {
  total_distributed: number;
  total_unassignable: number;
  reviewers: Array<{
    reviewer_id: string;
    reviewer_name: string;
    assigned_count: number;
  }>;
}

// ---- Task stats ----

export interface TaskStats {
  collections: {
    total: number;
    by_status: Record<string, number>;
  };
  episodes: {
    target: number;
    completed: number;
    discarded: number;
  };
  qc: {
    total: number;
    needs_review: number;
    approved: number;
    flagged: number;
    rejected: number;
    pending: number;
    pass_rate: number;
  };
  operators: number;
  stations: number;
  total_duration_secs: number;
}

// ---- Task dataset ----

export type TaskDatasetStatus = "building" | "syncing" | "queued" | "ready" | "failed";

export interface TaskDataset {
  id: string;
  task_id: string;
  s3_bucket: string | null;
  s3_prefix: string | null;
  status: TaskDatasetStatus;
  total_episodes: number;
  total_frames: number;
  total_duration_secs: number;
  total_bytes: number | null;
  source_collection_ids: string[];
  qc_filter_used: string | null;
  skipped_episodes: number;
  error_message: string | null;
  is_showcase: boolean;
  created_at: string;
  completed_at: string | null;
  version: number;
  last_synced_at: string | null;
}

export interface TaskDatasetListItem {
  task_id: string;
  task_name: string;
  // Dataset fields — null/default when no dataset exists
  id: string | null;
  s3_prefix: string | null;
  status: TaskDatasetStatus | null;
  total_episodes: number;
  total_frames: number;
  total_duration_secs: number;
  total_bytes: number | null;
  qc_filter_used: string | null;
  skipped_episodes: number;
  error_message: string | null;
  is_showcase: boolean;
  version: number;
  created_at: string | null;
  last_synced_at: string | null;
}

// ---- Showcase admin ----

export interface AdminTeleopDatasetItem {
  id: string;
  task_id: string;
  task_name: string;
  total_episodes: number;
  total_frames: number;
  total_duration_secs: number;
  total_bytes: number | null;
  is_showcase: boolean;
  created_at: string;
  completed_at: string | null;
}

export interface AdminEgoCategoryItem {
  name: string;
  segment_count: number;
  total_duration_s: number;
  has_overlay: number;
  has_rrd: number;
}

export interface AdminEgoCatalogSummary {
  total_segments: number;
  categories: AdminEgoCategoryItem[];
}

// ---- Model ----

export interface Model {
  id: string;
  name: string;
  version: string | null;
  description: string | null;
  model_type: ModelType;
  checkpoint_source: CheckpointSource;
  checkpoint_path: string | null;
  hf_repo_id: string | null;
  hf_revision: string | null;
  checkpoint_sha256: string | null;
  checkpoint_size_bytes: number | null;
  min_vram_mb: number | null;
  tags: string[] | null;
  input_shape: Record<string, unknown> | null;
  output_shape: Record<string, unknown> | null;
  config: Record<string, unknown> | null;
  is_active: boolean;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

// ---- Dashboard-specific types ----

export interface DashboardOverview {
  stations: { total: number; active: number };
  tasks: { total: number };
  collections: { total: number; in_progress: number };
  episodes: { total: number; completed: number; today: number };
  uploads: { pending: number; failed: number };
  users: { pending: number };
}

export interface ActivityEvent {
  id: string;
  event_type: string;
  message: string;
  entity_type: string | null;
  entity_id: string | null;
  created_at: string;
}

// ---- Admin Summary types ----

export interface AdminSummary {
  qc_summary: {
    needs_review: number;
    flagged: number;
    human_reviewed: number;
    pass_rate: number | null;
  };
  top_collections: {
    id: string;
    name: string;
    task_name: string;
    completed_episodes: number;
    target_episodes: number;
    progress_pct: number;
  }[];
  station_health: {
    online: number;
    idle: number;
    error: number;
    offline: number;
    pending_approval: number;
  };
  episodes_this_week: number;
  operator_leaderboard: {
    user_id: string;
    display_name: string;
    episodes_this_week: number;
    qc_pass_rate: number | null;
  }[];
  alerts: {
    type: string;
    message: string;
    count: number;
    link: string;
  }[];
  recently_completed: {
    id: string;
    name: string;
    task_name: string;
    completed_episodes: number;
    target_episodes: number;
    completed_at: string | null;
  }[];
}

// ---- Auth types ----

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
}

// ---- Paginated response ----

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  per_page: number;
  pages: number;
}

// ---- Annotation types ----

export type AnnotationStatus =
  | "draft"
  | "submitted"
  | "verified"
  | "rejected"
  | "exported";
export type AnnotationAssignmentStatus = "assigned" | "in_progress" | "submitted" | "verified" | "rejected";

export const ANNOTATION_TRANSITIONS: Record<AnnotationStatus, readonly AnnotationStatus[]> = {
  draft: ["submitted"],
  submitted: ["verified", "rejected"],
  verified: ["exported"],
  rejected: ["draft"],
  exported: [],
} as const;

export const ASSIGNMENT_TRANSITIONS: Record<AnnotationAssignmentStatus, readonly AnnotationAssignmentStatus[]> = {
  assigned: ["in_progress"],
  in_progress: ["submitted"],
  submitted: ["verified", "rejected"],
  rejected: ["in_progress"],
  verified: [],
} as const;

export interface VocabularyLabel {
  id: string;
  name: string;
  group: string | null;
  color: string | null;
  description: string | null;
  order: number;
}

export interface VocabularyGroup {
  id: string;
  name: string;
  order: number;
}

export interface Vocabulary {
  id: string;
  name: string;
  description: string | null;
  version: number;
  labels: VocabularyLabel[] | null;
  groups: VocabularyGroup[] | null;
  created_by: string | null;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
}

export interface TaskVocabulary {
  id: string;
  task_id: string;
  vocabulary_id: string;
  extra_labels: VocabularyLabel[] | null;
  vocabulary: Vocabulary | null;
  created_at: string;
}

export type BoundaryTier = "confirmed" | "likely" | "candidate" | "weak";

export interface SegmentConfidenceBreakdown {
  version?: number;
  method?: string;
  score?: number;
  weights?: {
    boundary?: number;
    agreement?: number;
    stability?: number;
  };
  components?: {
    boundary?: number;
    agreement?: number;
    stability?: number;
  };
  penalties?: {
    boundary_tier?: number;
    total?: number;
  };
  details?: {
    agreement_std?: number;
    boundary_tier_start?: BoundaryTier | null;
    boundary_tier_end?: BoundaryTier | null;
  };
}

export interface AnnotationSegment {
  id: string;
  start_frame: number;
  end_frame: number;
  label: string;
  label_text: string;
  narration: string | null;
  confidence: number | null;
  confidence_breakdown?: SegmentConfidenceBreakdown | null;
  source: string;
  group: string | null;
  boundary_tier_start: BoundaryTier | null;
  boundary_tier_end: BoundaryTier | null;
  needs_review: boolean;
  arm_actions?: Record<string, { label: string }>;
  arm_disagreement?: boolean;
}

export interface BoundaryCandidate {
  frame_index: number;
  confidence: number;
  tier: BoundaryTier;
  cost_reduction: number;
  frame_spread: number;
  voters: string[];
  voter_count: number;
  contradiction: boolean;
  contradicting_vlms: string[];
}

export interface Annotation {
  id: string;
  episode_id: string;
  vocabulary_id: string | null;
  version: number;
  status: AnnotationStatus;
  segments: AnnotationSegment[] | null;
  metadata: Record<string, unknown> | null;
  source: string;
  created_by: string | null;
  created_at: string;
}

export interface AnnotationAssignment {
  id: string;
  episode_id: string;
  task_id: string;
  annotator_id: string;
  status: AnnotationAssignmentStatus;
  rejection_notes: string | null;
  assigned_at: string;
  assigned_by: string | null;
  started_at: string | null;
  submitted_at: string | null;
  verified_at: string | null;
  // Enriched fields from joins
  episode_index?: number;
  task_name?: string;
  annotator_name?: string;
  collection_name?: string | null;
}

export interface AnnotatorQueueItem extends AnnotationAssignment {
  episode_index: number;
  task_name: string;
  collection_name: string | null;
}

export interface AnnotatorQueueGroup {
  task_id: string;
  task_name: string;
  total: number;
  done: number;
  items: AnnotatorQueueItem[];
}

export interface AnnotateDistributeResponse {
  total_distributed: number;
  assignments: Array<{
    annotator_id: string;
    annotator_name: string;
    assigned_count: number;
  }>;
}

export interface AnnotatorStats {
  annotator_id: string;
  annotator_name: string;
  completion_count: number;
  rejection_count: number;
  in_progress_count: number;
  total_assigned: number;
  average_turnaround_hours: number | null;
}

export interface ReviewQueueItem {
  assignment_id: string;
  episode_id: string;
  episode_index: number;
  task_id: string;
  task_name: string;
  annotator_id: string;
  annotator_name: string;
  submitted_at: string | null;
  segments_count: number;
  annotation_id: string | null;
  annotation_version: number | null;
}

// ---- Ego data types ----

export type EgoDatasetStatus = "active" | "approved" | "archived" | "processing";
export type EgoEpisodeStatus = "uploading" | "uploaded" | "processing" | "processed" | "failed" | "archived";
export interface EgoDataset {
  id: string;
  name: string;
  description: string | null;
  tags: string[] | null;
  collector_id: string | null;
  facility_id: string | null;
  device_id: string | null;
  s3_bucket: string | null;
  s3_prefix: string | null;
  episode_count: number;
  total_duration_s: number;
  total_size_bytes: number;
  status: EgoDatasetStatus;
  extra_metadata: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface EgoEpisode {
  id: string;
  dataset_id: string;
  filename: string;
  session_name: string | null;
  status: EgoEpisodeStatus;
  frame_count: number;
  duration_s: number;
  resolution_w: number | null;
  resolution_h: number | null;
  fps: number | null;
  file_size_bytes: number | null;
  sha256: string | null;
  s3_key: string | null;
  recorded_at: string | null;
  camera_serial: string | null;
  has_depth: boolean;
  has_imu: boolean;
  intrinsics: Record<string, unknown> | null;
  rgb_codec?: number | null;
  depth_codec?: number | null;
  qc_status: "pending" | "passed" | "flagged" | "rejected";
  qc_metrics: Record<string, unknown> | null;
  qc_reviewer_id: string | null;
  qc_notes: string | null;
  qc_reviewed_at: string | null;
  proxy_status: "pending" | "generating" | "ready" | "failed";
  proxy_video_key: string | null;
  failure_reason: string | null;
  category: string | null;
  subcategory: string | null;
  suggested_intervals: Record<string, unknown> | null;
  camera_info: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface EgoStats {
  total_datasets: number;
  total_episodes: number;
  total_duration_s: number;
  total_size_bytes: number;
  total_hours: number;
  episode_status_counts?: Record<string, number>;
  proxy_status_counts: Record<string, number>;
}

export interface EgoSegment {
  id: string;
  episode_id: string;
  dataset_id: string;
  source_job_id: string | null;
  start_s: number;
  end_s: number;
  duration_s: number;
  s3_key: string | null;
  file_size_bytes: number | null;
  status: string;
  clean_key: string | null;
  hamer_key: string | null;
  rrd_key: string | null;
  overlay_key: string | null;
  hand_coverage: number | null;
  mean_hand_confidence: number | null;
  camera_info: Record<string, unknown> | null;
  category: string | null;
  subcategory: string | null;
  egodex_keys: string[] | null;
  created_at: string;
  updated_at: string;
}

// ---- Shift schedule types ----

export type ShiftType = "morning" | "afternoon" | "night";
export type ShiftAssignmentSource = "template" | "manual";
export type ShiftCategory = "teleop" | "ego";

export interface ShiftTemplateEntry {
  id: string;
  template_id: string;
  day_of_week: number;
  shift_type: ShiftType;
  operator_id: string;
}

export interface ShiftTemplate {
  id: string;
  name: string;
  category: ShiftCategory;
  is_active: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
  entries: ShiftTemplateEntry[];
}

export interface ShiftCollectionLink {
  id: string;
  shift_assignment_id: string;
  collection_id: string;
  assigned_by: string;
  assigned_at: string;
}

export interface ShiftAssignment {
  id: string;
  date: string;
  shift_type: ShiftType;
  category: ShiftCategory;
  operator_id: string;
  operator_name: string | null;
  operator_role: UserRole | null;
  source: ShiftAssignmentSource;
  template_id: string | null;
  notes: string | null;
  created_by: string;
  created_at: string;
  collections: ShiftCollectionLink[];
}

export interface ConflictDetail {
  operator_id: string;
  operator_name: string | null;
  date: string;
  shift_type: ShiftType;
  conflicting_category: string;
}

export interface WeekSchedule {
  week_start: string;
  category: ShiftCategory;
  assignments: ShiftAssignment[];
  cross_category_conflicts: ShiftAssignment[];
}

export interface MyScheduledShift {
  id: string;
  date: string;
  shift_type: ShiftType;
  source: ShiftAssignmentSource;
  notes: string | null;
  collections: ShiftCollectionLink[];
}

export interface ShiftPlanOperator {
  id: string;
  shift_plan_id: string;
  operator_id: string;
  operator_name: string | null;
  assigned_by: string;
  assigned_at: string;
}

export interface ShiftPlan {
  id: string;
  date: string;
  shift_type: ShiftType;
  collection_id: string;
  collection_name: string | null;
  task_name: string | null;
  target_episodes: number;
  completed_episodes: number;
  total_duration_secs: number;
  notes: string | null;
  operators: ShiftPlanOperator[];
  created_by: string;
  created_at: string;
}

export interface ShiftDetail {
  date: string;
  shift_type: ShiftType;
  category: ShiftCategory;
  assignments: ShiftAssignment[];
  plans: ShiftPlan[];
  cross_category_conflicts: ShiftAssignment[];
}

export interface ApplyTemplateResponse {
  created: ShiftAssignment[];
  conflicts: ConflictDetail[];
}

export const SHIFT_LABELS: Record<ShiftType, { label: string; time: string }> = {
  morning: { label: "Morning", time: "8 AM - 4 PM" },
  afternoon: { label: "Afternoon", time: "4 PM - 12 AM" },
  night: { label: "Night", time: "12 AM - 8 AM" },
} as const;

export const DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;

export interface ScheduleConfig {
  facility_timezone: string;
  shift_windows: Record<string, { label: string; time: string }>;
}

// ---- Productivity Analytics ----

export interface OperatorProductivity {
  operator_id: string;
  operator_name: string | null;
  episode_count: number;
  total_duration_secs: number;
  avg_duration_secs: number;
  qc_approved: number;
  qc_rejected: number;
  qc_pass_rate: number | null;
}

export interface HourlyBucket {
  hour: number;
  episode_count: number;
  total_duration_secs: number;
}

export interface DailyBucket {
  date: string;
  episode_count: number;
  total_duration_secs: number;
}

export interface OperatorDailyBucket {
  operator_id: string;
  operator_name: string | null;
  date: string;
  episode_count: number;
  total_duration_secs: number;
}

export interface ProductivityAnalytics {
  start_date: string;
  end_date: string;
  operators: OperatorProductivity[];
  hourly: HourlyBucket[];
  daily: DailyBucket[];
  operator_daily: OperatorDailyBucket[];
  prior_episode_count: number;
  prior_total_duration_secs: number;
}

// ---- Ego Data ----

export interface EgoEpisodeListItem extends EgoEpisode {
  dataset_name: string | null;
  segment_count: number;
}

export interface PaginatedEgoEpisodes {
  items: EgoEpisodeListItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface EgoInterval {
  start_s: number;
  end_s: number;
  duration_s: number;
  hand_presence_fraction?: number;
}
