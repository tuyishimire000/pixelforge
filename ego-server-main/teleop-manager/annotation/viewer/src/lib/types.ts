export interface VocabularyLabel {
  id: string;
  name: string;
  group: string | null;
  color: string | null;
  description: string | null;
  order: number;
}

export interface PipelineContext {
  started_at: string;
  dataset_root: string;
  episode_index: number;
  chunk_index: number;
  parquet_path: string;
  video_paths: Record<string, string>;
  fps: number;
  frame_count: number;
  task_context: Record<string, unknown>;
  config: Record<string, unknown>;
}

export interface PipelineSummary {
  started_at: string;
  finished_at: string;
  elapsed_seconds: number;
  adapters_used: string[];
  adapter_cost_usd: number;
  total_frames: number;
  segments_final: number;
  overall_agreement: number;
  boundary_stats: Record<string, unknown>;
  narration_correction_synthesis: Record<string, unknown> | null;
  segment_summary: string[];
}

export interface EpisodeListItem {
  id: string;
  runDir: string;
  taskName: string;
  datasetName: string;
  hasEdits: boolean;
  segmentCount: number;
  episodeIndex: number;
}

export type SaveStatus = "saved" | "saving" | "error" | "idle";
