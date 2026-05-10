// TanStack Query hooks for task-level annotation distribution and pipeline triggers.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import { assignmentKeys } from "@/lib/api/annotation-assignments";
import { ensembleKeys } from "@/lib/api/ensemble-runs";
import type { PipelineConfigOverride } from "@/lib/api/ensemble-runs";

// ---- Types ----

interface DistributeAnnotationsResult {
  total_distributed: number;
  total_unassignable: number;
  assignments: { annotator_id: string; annotator_name: string; assigned_count: number }[];
  message?: string;
}

interface RunPipelineResult {
  triggered: number;
  episode_ids: string[];
  message?: string;
}

export interface PipelineRunInfo {
  run_id: string;
  status: string;  // pending | running | completed | failed
  error_message: string | null;
  total_cost: number | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string | null;
}

export interface PipelineEpisode {
  id: string;
  episode_index: number;
  collection_name: string | null;
  camera_names: string[];
  pipeline_run: PipelineRunInfo | null;
}

interface PipelineEpisodesResponse {
  episodes: PipelineEpisode[];
  available_cameras: string[];
}

// ---- Query keys ----

export const taskAnnotationKeys = {
  pipelineEpisodes: (taskId: string) => ["tasks", taskId, "pipeline-episodes"] as const,
};

// ---- Hooks ----

/** Distribute QC-approved episodes to annotator pool for a task. */
export function useDistributeTaskAnnotations(taskId: string) {
  const queryClient = useQueryClient();
  return useMutation<DistributeAnnotationsResult>({
    mutationFn: () =>
      apiClient.post<DistributeAnnotationsResult>(
        `/api/v1/tasks/${taskId}/distribute-annotations`,
        {},
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
      queryClient.invalidateQueries({ queryKey: ["tasks", taskId, "assignees"] });
    },
  });
}

/** Get QC-approved episodes with their latest ensemble run status. */
export function useTaskPipelineEpisodes(taskId: string, enabled = true) {
  return useQuery<PipelineEpisodesResponse>({
    queryKey: taskAnnotationKeys.pipelineEpisodes(taskId),
    queryFn: () =>
      apiClient.get<PipelineEpisodesResponse>(
        `/api/v1/tasks/${taskId}/pipeline-episodes`,
      ),
    enabled,
    refetchInterval: 15_000,
  });
}

/** Trigger ensemble pipeline for episodes in a task. Optionally pass specific episode_ids. */
export function useRunTaskPipeline(taskId: string) {
  const queryClient = useQueryClient();
  return useMutation<RunPipelineResult, Error, { episode_ids?: string[]; config?: PipelineConfigOverride } | void>({
    mutationFn: (body) =>
      apiClient.post<RunPipelineResult>(
        `/api/v1/tasks/${taskId}/run-pipeline`,
        body ?? {},
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ensembleKeys.all });
      queryClient.invalidateQueries({
        queryKey: taskAnnotationKeys.pipelineEpisodes(taskId),
      });
    },
  });
}
