// TanStack Query hooks for ensemble pipeline operations.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import { assignmentKeys } from "@/lib/api/annotation-assignments";

// ---- Types ----

export interface EnsembleRunBatchResponse {
  run_ids: string[];
  episode_count: number;
  message: string;
}

export interface EnsembleRunListItem {
  id: string;
  episode_id: string;
  status: string;
  total_cost: number | null;
  error_message: string | null;
  retry_count: number;
  triggered_by: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface EnsembleStatusSummary {
  pending: number;
  running: number;
  completed: number;
  failed: number;
  total: number;
}

export interface PipelineConfigOverride {
  min_segment_frames?: number;
  camera_selection_mode?: "auto" | "preferred_first" | "allowlist_only";
  camera_allowlist?: string[];
  camera_preferred_order?: string[];
  camera_strict?: boolean;
  wrist_camera_enabled?: boolean;
  wrist_camera_auto_detect?: boolean;
  wrist_camera_left_name?: string | null;
  wrist_camera_right_name?: string | null;
  wrist_camera_required_sides?: "none" | "any" | "both";
  narration_factual_review_use_wrist_cameras?: boolean;
  adapter_camera_count?: {
    gemini?: number;
    claude?: number;
    gpt?: number;
  };
}

export interface EnsembleBatchRequest {
  episode_ids: string[];
  config?: PipelineConfigOverride;
  max_budget_usd?: number;
}

// ---- Query keys ----

export const ensembleKeys = {
  all: ["ensemble-runs"] as const,
  statusSummary: ["ensemble-runs", "status-summary"] as const,
  forEpisode: (episodeId: string) =>
    ["ensemble-runs", "episode", episodeId] as const,
};

// ---- Hooks ----

/** Trigger ensemble pipeline for a batch of episodes. */
export function useTriggerEnsembleBatch() {
  const queryClient = useQueryClient();
  return useMutation<EnsembleRunBatchResponse, Error, EnsembleBatchRequest>({
    mutationFn: (body) =>
      apiClient.post<EnsembleRunBatchResponse>(
        "/api/v1/ensemble-runs/batch",
        body,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ensembleKeys.all });
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
    },
  });
}

/** Retry a failed ensemble run for a specific episode. */
export function useRetryEnsembleRun() {
  const queryClient = useQueryClient();
  return useMutation<EnsembleRunListItem, Error, string>({
    mutationFn: (episodeId) =>
      apiClient.post<EnsembleRunListItem>(
        `/api/v1/ensemble-runs/${episodeId}/retry`,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ensembleKeys.all });
    },
  });
}

/** Get pipeline status summary (pending/running/completed/failed counts). */
export function useEnsembleStatusSummary() {
  return useQuery<EnsembleStatusSummary>({
    queryKey: ensembleKeys.statusSummary,
    queryFn: () =>
      apiClient.get<EnsembleStatusSummary>(
        "/api/v1/ensemble-runs/status-summary",
      ),
    refetchInterval: 30_000,
  });
}

/** Get ensemble run history for a specific episode. */
export function useEnsembleRunsForEpisode(episodeId: string | null) {
  return useQuery<EnsembleRunListItem[]>({
    queryKey: ensembleKeys.forEpisode(episodeId!),
    queryFn: () =>
      apiClient.get<EnsembleRunListItem[]>(
        `/api/v1/ensemble-runs/episode/${episodeId}`,
      ),
    enabled: !!episodeId,
  });
}
