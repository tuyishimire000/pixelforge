export interface TeleopDataset {
  id: string;
  task_name: string;
  task_description: string | null;
  total_episodes: number;
  total_frames: number;
  total_duration_secs: number;
  total_bytes: number | null;
  created_at: string;
}

export interface TeleopEpisode {
  id: string;
  episode_index: number;
  frame_count: number;
  duration_secs: number;
  video_paths: Record<string, string> | null;
  camera_config: Array<Record<string, unknown>> | null;
  thumbnail_url: string | null;
}

export interface TeleopCatalog {
  datasets: TeleopDataset[];
  total: number;
}

export interface RobotConfig {
  schema_version?: number;
  robot_type?: string;
  arm_platform?: string | null;
  custom_arm_name?: string | null;
  cameras?: Array<{ name: string; type?: string; resolution?: string }>;
  [key: string]: unknown;
}

export interface TeleopDatasetDetail {
  dataset: TeleopDataset;
  episodes: TeleopEpisode[];
  camera_names: string[];
  robot_config: RobotConfig | null;
}
