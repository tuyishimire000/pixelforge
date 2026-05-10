// TanStack Query hooks for upload monitoring.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Upload } from "@/lib/types";

// ---- Query keys ----

const uploadKeys = {
  all: ["uploads"] as const,
  list: (stationId?: string | null, status?: string | null) =>
    ["uploads", stationId ?? "all", status ?? "all"] as const,
  summary: (stationId?: string | null) =>
    ["upload-summary", stationId ?? "all"] as const,
};

// ---- Response types ----

export interface UploadSummary {
  counts: Record<string, number>;
}

export interface StationUploadStats {
  station_id: string;
  station_name: string;
  is_archived: boolean;
  total_episodes: number;
  completed_episodes: number;
  discarded_episodes: number;
  uploads_pending: number;
  uploads_uploading: number;
  uploads_completed: number;
  uploads_failed: number;
  awaiting_upload: number;
}

// ---- Hooks ----

export function useUploads(stationId?: string | null, status?: string | null) {
  const params = new URLSearchParams();
  if (stationId) params.set("station_id", stationId);
  if (status) params.set("status_filter", status);
  const qs = params.toString();
  const path = `/api/v1/dataset-uploads${qs ? `?${qs}` : ""}`;

  return useQuery<Upload[]>({
    queryKey: uploadKeys.list(stationId, status),
    queryFn: () => apiClient.get<Upload[]>(path),
    refetchInterval: 30_000,
  });
}

export function useUploadSummary(stationId?: string | null) {
  const params = new URLSearchParams();
  if (stationId) params.set("station_id", stationId);
  const qs = params.toString();
  const path = `/api/v1/dataset-uploads/summary${qs ? `?${qs}` : ""}`;

  return useQuery<UploadSummary>({
    queryKey: uploadKeys.summary(stationId),
    queryFn: () => apiClient.get<UploadSummary>(path),
    refetchInterval: 30_000,
  });
}

export function useUploadStationStats() {
  return useQuery<StationUploadStats[]>({
    queryKey: ["upload-station-stats"],
    queryFn: () =>
      apiClient.get<StationUploadStats[]>(
        "/api/v1/dataset-uploads/station-stats"
      ),
    refetchInterval: 30_000,
  });
}

export function useRetryUpload() {
  const queryClient = useQueryClient();
  return useMutation<Upload, Error, string>({
    mutationFn: (uploadId) =>
      apiClient.post<Upload>(`/api/v1/dataset-uploads/${uploadId}/retry`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["uploads"] });
      queryClient.invalidateQueries({ queryKey: ["upload-summary"] });
    },
  });
}

export function useDeleteUpload() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (uploadId) =>
      apiClient.delete(`/api/v1/dataset-uploads/${uploadId}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["uploads"] });
      queryClient.invalidateQueries({ queryKey: ["upload-summary"] });
    },
  });
}
