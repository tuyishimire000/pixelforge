// TanStack Query hooks for episode-level data fetching.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";

// ---- Types ----

export interface CameraVideo {
  name: string;
  key: string;
  url: string;
  expires_in: number;
}

interface CameraVideosResponse {
  cameras: CameraVideo[];
}

// ---- Parquet types ----

export interface ParquetColumnData {
  type: string;
  dimensions: number;
  data: number[] | number[][];
}

export interface ParquetDataResponse {
  episode_id: string;
  total_frames: number;
  fps: number;
  returned_frames: number;
  offset: number;
  columns: Record<string, ParquetColumnData>;
  column_names: string[];
  numeric_columns: string[];
  is_bimanual: boolean;
}

// ---- Query key factory ----

export const episodeKeys = {
  all: ["episodes"] as const,
  detail: (id: string) => ["episodes", id] as const,
  cameraVideos: (episodeId: string) =>
    ["episodes", episodeId, "camera-videos"] as const,
  parquetData: (episodeId: string, columns?: string[], downsample?: number) =>
    ["episodes", episodeId, "parquet-data", columns?.join(",") ?? "all", downsample ?? 1] as const,
};

// ---- Hooks ----

/** Fetch presigned URLs for all camera videos of an episode. */
export function useEpisodeCameraVideos(episodeId: string | null) {
  return useQuery<CameraVideosResponse>({
    queryKey: episodeKeys.cameraVideos(episodeId!),
    queryFn: () =>
      apiClient.get<CameraVideosResponse>(
        `/api/v1/episodes/${episodeId}/camera-videos`,
      ),
    enabled: !!episodeId,
    staleTime: 50 * 60 * 1000, // 50 minutes (URLs expire in 60 min)
  });
}

/** Reassign an episode to a different task. */
export function useReassignEpisode() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ episodeId, targetTaskId }: { episodeId: string; targetTaskId: string }) =>
      apiClient.post(`/api/v1/episodes/${episodeId}/reassign`, {
        target_task_id: targetTaskId,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: episodeKeys.all });
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
      queryClient.invalidateQueries({ queryKey: ["qc-task-summary"] });
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
}

/** Fetch parquet telemetry data for an episode (server-side reading). */
export function useEpisodeParquetData(
  episodeId: string | null,
  options?: { columns?: string[]; downsample?: number; limit?: number },
) {
  const params = new URLSearchParams();
  if (options?.columns?.length) params.set("columns", options.columns.join(","));
  if (options?.downsample) params.set("downsample", String(options.downsample));
  if (options?.limit) params.set("limit", String(options.limit));

  const qs = params.toString();
  return useQuery<ParquetDataResponse>({
    queryKey: episodeKeys.parquetData(
      episodeId!,
      options?.columns,
      options?.downsample,
    ),
    queryFn: () =>
      apiClient.get<ParquetDataResponse>(
        `/api/v1/episodes/${episodeId}/parquet-data${qs ? `?${qs}` : ""}`,
      ),
    enabled: !!episodeId,
    staleTime: 10 * 60 * 1000,
  });
}
