// TanStack Query hooks for QC review queue.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import { assignmentKeys } from "@/lib/api/annotation-assignments";
import { taskAnnotationKeys } from "@/lib/api/task-annotations";
import type { QcResult, QcStatus, QcCollectionStats, QcAssignment, QcDistributeResponse } from "@/lib/types";

// ---- Task summary ----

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

export function useQcTaskSummary() {
  return useQuery<QcTaskSummary[]>({
    queryKey: ["qc-task-summary"],
    queryFn: () => apiClient.get<QcTaskSummary[]>("/api/v1/qc/tasks/summary"),
    refetchInterval: 30_000,
  });
}

// ---- Task priority ----

export function useUpdateTaskPriority() {
  const queryClient = useQueryClient();
  return useMutation<{ updated: number }, Error, { task_ids: string[] }>({
    mutationFn: (body) =>
      apiClient.patch<{ updated: number }>("/api/v1/qc/tasks/priority", body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["qc-task-summary"] });
    },
  });
}

// ---- Queue ----

interface QcQueueFilter {
  collection_id?: string | null;
  task_id?: string | null;
  assigned_to_me?: boolean;
}

export function useQcQueue(filter?: QcQueueFilter) {
  const params = new URLSearchParams();
  if (filter?.collection_id) params.set("collection_id", filter.collection_id);
  if (filter?.task_id) params.set("task_id", filter.task_id);
  if (filter?.assigned_to_me) params.set("assigned_to_me", "true");
  const qs = params.toString();
  const url = qs ? `/api/v1/qc/queue?${qs}` : "/api/v1/qc/queue";

  return useQuery<QcResult[]>({
    queryKey: ["qc-queue", filter?.collection_id ?? null, filter?.task_id ?? null, filter?.assigned_to_me ?? false],
    queryFn: () => apiClient.get<QcResult[]>(url),
    refetchInterval: 30_000,
  });
}

export function useQcResult(id: string | null) {
  return useQuery<QcResult>({
    queryKey: ["qc-result", id],
    queryFn: () => apiClient.get<QcResult>(`/api/v1/qc/${id}`),
    enabled: !!id,
  });
}

interface QcUpdatePayload {
  status?: QcStatus;
  notes?: string;
}

export function useUpdateQc() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: QcUpdatePayload & { id: string }) =>
      apiClient.patch<QcResult>(`/api/v1/qc/${id}`, body),
    onSuccess: (data, variables) => {
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
      queryClient.invalidateQueries({ queryKey: ["qc-task-summary"] });
      queryClient.invalidateQueries({ queryKey: ["qc-result", variables.id] });
      queryClient.invalidateQueries({ queryKey: ["qc-review-progress"] });
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
      if (data.task_id) {
        queryClient.invalidateQueries({ queryKey: taskAnnotationKeys.pipelineEpisodes(data.task_id) });
        queryClient.invalidateQueries({ queryKey: ["tasks", data.task_id, "stats"] });
      } else {
        queryClient.invalidateQueries({
          predicate: (query) =>
            Array.isArray(query.queryKey) &&
            query.queryKey[0] === "tasks" &&
            query.queryKey[2] === "pipeline-episodes",
        });
        queryClient.invalidateQueries({
          predicate: (query) =>
            Array.isArray(query.queryKey) &&
            query.queryKey[0] === "tasks" &&
            query.queryKey[2] === "stats",
        });
      }
    },
  });
}

interface BatchUpdateItem {
  id: string;
  status: QcStatus;
  notes?: string;
}

export function useBatchUpdateQc() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (items: BatchUpdateItem[]) => {
      const results = await Promise.allSettled(
        items.map(({ id, ...body }) =>
          apiClient.patch<QcResult>(`/api/v1/qc/${id}`, body)
        )
      );
      const failures = results.filter((r) => r.status === "rejected");
      if (failures.length > 0) {
        throw new Error(`${failures.length} of ${items.length} updates failed`);
      }
      return results
        .filter((r): r is PromiseFulfilledResult<QcResult> => r.status === "fulfilled")
        .map((r) => r.value);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
      queryClient.invalidateQueries({ queryKey: ["qc-task-summary"] });
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
      queryClient.invalidateQueries({
        predicate: (query) =>
          Array.isArray(query.queryKey) &&
          query.queryKey[0] === "tasks" &&
          query.queryKey[2] === "pipeline-episodes",
      });
      queryClient.invalidateQueries({
        predicate: (query) =>
          Array.isArray(query.queryKey) &&
          query.queryKey[0] === "tasks" &&
          query.queryKey[2] === "stats",
      });
    },
  });
}

interface ProxyVideoUrlResponse {
  url: string;
  expires_in: number;
}

export interface CameraVideo {
  name: string;
  key: string;
  url: string | null;
  expires_in: number | null;
}

interface CameraVideosResponse {
  cameras: CameraVideo[];
}

export function useRecheckQc() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (qcId: string) =>
      apiClient.post<QcResult>(`/api/v1/qc/${qcId}/recheck`, {}),
    onSuccess: (_data, qcId) => {
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
      queryClient.invalidateQueries({ queryKey: ["qc-result"] });
      queryClient.invalidateQueries({ queryKey: ["qc-task-summary"] });
      queryClient.invalidateQueries({ queryKey: ["qc-result", qcId] });
      queryClient.invalidateQueries({
        predicate: (query) =>
          Array.isArray(query.queryKey) &&
          query.queryKey[0] === "tasks" &&
          query.queryKey[2] === "stats",
      });
    },
  });
}

export function useRenameCameras() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      episodeId,
      mappings,
    }: {
      episodeId: string;
      qcId: string;
      mappings: Record<string, string>;
    }) =>
      apiClient.post(`/api/v1/episodes/${episodeId}/rename-cameras`, {
        mappings,
      }),
    onSuccess: (_data, { qcId }) => {
      queryClient.invalidateQueries({ queryKey: ["qc-camera-videos", qcId] });
      queryClient.invalidateQueries({ queryKey: ["qc-result", qcId] });
    },
  });
}

export function useProxyVideoUrl(qcId: string | null) {
  return useQuery<ProxyVideoUrlResponse>({
    queryKey: ["qc-proxy-video", qcId],
    queryFn: () =>
      apiClient.get<ProxyVideoUrlResponse>(
        `/api/v1/qc/${qcId}/proxy-video-url`
      ),
    enabled: !!qcId,
    staleTime: 50 * 60 * 1000, // 50 minutes (URL expires in 60 min)
  });
}

/** Primary camera names — the main env/overview camera loaded by default. */
const PRIMARY_CAMERAS = ["cam_high", "cam_top", "cam_env1"];

/** Pick the best primary camera from a list of available names. */
export function pickPrimaryCamera(names: string[]): string | null {
  for (const pref of PRIMARY_CAMERAS) {
    if (names.includes(pref)) return pref;
  }
  return names[0] ?? null;
}

export function useCameraVideos(qcId: string | null, cameras?: string[]) {
  const qs = cameras?.length
    ? `?${cameras.map((c) => `cameras=${encodeURIComponent(c)}`).join("&")}`
    : "";
  return useQuery<CameraVideosResponse>({
    queryKey: ["qc-camera-videos", qcId, cameras ?? null],
    queryFn: () =>
      apiClient.get<CameraVideosResponse>(
        `/api/v1/qc/${qcId}/camera-videos${qs}`
      ),
    enabled: !!qcId,
    staleTime: 50 * 60 * 1000, // 50 minutes (URLs expire in 60 min)
  });
}

/** Fetch a presigned URL for a single additional camera (merges into cache). */
export function useLoadCamera() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ qcId, camera }: { qcId: string; camera: string }) => {
      const resp = await apiClient.get<CameraVideosResponse>(
        `/api/v1/qc/${qcId}/camera-videos?cameras=${encodeURIComponent(camera)}`
      );
      return resp.cameras.find((c) => c.name === camera) ?? null;
    },
    onSuccess: (loaded, { qcId }) => {
      if (!loaded) return;
      // Merge the newly loaded URL into any existing cache entries for this qcId
      queryClient.setQueriesData<CameraVideosResponse>(
        { queryKey: ["qc-camera-videos", qcId] },
        (old) => {
          if (!old) return old;
          return {
            cameras: old.cameras.map((c) =>
              c.name === loaded.name ? { ...c, url: loaded.url, expires_in: loaded.expires_in } : c
            ),
          };
        },
      );
    },
  });
}

export function useMyQcAssignments(collectionId?: string | null) {
  const params = new URLSearchParams();
  if (collectionId) params.set("collection_id", collectionId);
  const qs = params.toString();
  const url = qs ? `/api/v1/qc/my-assignments?${qs}` : "/api/v1/qc/my-assignments";

  return useQuery<QcAssignment[]>({
    queryKey: ["qc-my-assignments", collectionId ?? null],
    queryFn: () => apiClient.get<QcAssignment[]>(url),
    refetchInterval: 30_000,
  });
}

export function useDistributeQc() {
  const queryClient = useQueryClient();
  return useMutation<QcDistributeResponse, Error, string>({
    mutationFn: (taskId: string) =>
      apiClient.post<QcDistributeResponse>(`/api/v1/tasks/${taskId}/distribute-qc`, {}),
    onSuccess: (_data, taskId) => {
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
      queryClient.invalidateQueries({ queryKey: ["qc-my-assignments"] });
      queryClient.invalidateQueries({ queryKey: ["tasks", taskId, "reviewers"] });
    },
  });
}

export function useQcCollectionStats(collectionId: string | null) {
  return useQuery<QcCollectionStats>({
    queryKey: ["qc-collection-stats", collectionId],
    queryFn: () =>
      apiClient.get<QcCollectionStats>(
        `/api/v1/qc/collection/${collectionId}/stats`
      ),
    enabled: !!collectionId,
    staleTime: 60_000, // 60s
  });
}

// ---- Queue-based review: claim / pre-claim / progress ----

export interface QcClaimResponse {
  qc_result: QcResult | null;
  cameras: CameraVideo[] | null;
  remaining: number;
}

export interface QcReviewProgress {
  approved: number;
  rejected: number;
  total_reviewed: number;
  today_reviewed: number;
  today_approved: number;
  today_rejected: number;
  avg_seconds_per_review: number | null;
  today_avg_seconds_per_review: number | null;
  remaining: number;
}

export function useClaimQcReview() {
  return useMutation<QcClaimResponse>({
    mutationFn: () =>
      apiClient.post<QcClaimResponse>("/api/v1/qc/review/claim", {}),
  });
}

export function usePreClaimQcReview() {
  return useMutation<QcClaimResponse>({
    mutationFn: () =>
      apiClient.post<QcClaimResponse>("/api/v1/qc/review/pre-claim", {}),
  });
}

export function useQcReviewProgress() {
  return useQuery<QcReviewProgress>({
    queryKey: ["qc-review-progress"],
    queryFn: () =>
      apiClient.get<QcReviewProgress>("/api/v1/qc/review/my-progress"),
    refetchInterval: 60_000,
  });
}
