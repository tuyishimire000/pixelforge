// TanStack Query hooks for ego data management.

import {
  useQuery,
  useMutation,
  useQueryClient,
  keepPreviousData,
} from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { EgoDataset, EgoEpisode, EgoStats, EgoSegment, PaginatedEgoEpisodes, AdminTeleopDatasetItem, AdminEgoCatalogSummary } from "@/lib/types";

// ---- Query keys ----

export const egoKeys = {
  all: ["ego"] as const,
  datasets: (facilityId?: string | null, status?: string | null) =>
    ["ego", "datasets", facilityId ?? "all", status ?? "all"] as const,
  dataset: (id: string) => ["ego", "datasets", id] as const,
  episodes: (datasetId: string, status?: string | null) =>
    ["ego", "episodes", datasetId, status ?? "all"] as const,
  episode: (id: string) => ["ego", "episodes", "detail", id] as const,
  presign: (id: string, type: string) => ["ego", "presign", id, type] as const,
  segments: (episodeId: string) => ["ego", "episodes", episodeId, "segments"] as const,
  globalEpisodes: (filters: Record<string, string | undefined>) =>
    ["ego", "global-episodes", filters] as const,
  reviewQueueAll: ["ego", "review-queue"] as const,
  reviewQueue: (datasetId?: string | null, page?: number) =>
    ["ego", "review-queue", datasetId ?? "all", page ?? 1] as const,
  stats: ["ego", "stats"] as const,
  pipeline: [...["ego"], "pipeline"] as const,
  showcase: [...["ego"], "showcase", "access-codes"] as const,
  reviewClaim: ["ego", "review", "claim"] as const,
  reviewMyProgress: ["ego", "review", "my-progress"] as const,
  reviewStats: ["ego", "review", "stats"] as const,
};

// ---- Datasets ----

export function useEgoDatasets(facilityId?: string | null, status?: string | null) {
  const params = new URLSearchParams();
  if (facilityId) params.set("facility_id", facilityId);
  if (status) params.set("dataset_status", status);
  const qs = params.toString();

  return useQuery<EgoDataset[]>({
    queryKey: egoKeys.datasets(facilityId, status),
    queryFn: () => apiClient.get<EgoDataset[]>(`/api/v1/ego/datasets${qs ? `?${qs}` : ""}`),
    refetchInterval: 30_000,
  });
}

export function useEgoDataset(id: string | null) {
  return useQuery<EgoDataset>({
    queryKey: egoKeys.dataset(id!),
    queryFn: () => apiClient.get<EgoDataset>(`/api/v1/ego/datasets/${id}`),
    enabled: !!id,
  });
}

interface EgoDatasetUpdatePayload {
  status?: string;
  name?: string;
  description?: string | null;
  tags?: string[] | null;
}

export function useUpdateEgoDataset(datasetId: string | null) {
  const queryClient = useQueryClient();
  return useMutation<EgoDataset, Error, EgoDatasetUpdatePayload>({
    mutationFn: (payload) =>
      apiClient.patch<EgoDataset>(`/api/v1/ego/datasets/${datasetId!}`, payload),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: egoKeys.dataset(data.id) });
      queryClient.invalidateQueries({ queryKey: egoKeys.all });
    },
  });
}

// ---- Episodes ----

export function useEgoEpisodes(
  datasetId: string | null,
  status?: string | null,
) {
  const params = new URLSearchParams();
  if (status) params.set("episode_status", status);
  const qs = params.toString();

  return useQuery<EgoEpisode[]>({
    queryKey: egoKeys.episodes(datasetId!, status),
    queryFn: () =>
      apiClient.get<EgoEpisode[]>(
        `/api/v1/ego/datasets/${datasetId}/episodes${qs ? `?${qs}` : ""}`,
      ),
    enabled: !!datasetId,
    refetchInterval: 30_000,
  });
}

export function useEgoEpisode(
  id: string | null,
  opts?: { refetchInterval?: number | false | ((query: { state: { data: EgoEpisode | undefined } }) => number | false) },
) {
  return useQuery<EgoEpisode>({
    queryKey: egoKeys.episode(id!),
    queryFn: () => apiClient.get<EgoEpisode>(`/api/v1/ego/episodes/${id}`),
    enabled: !!id,
    placeholderData: keepPreviousData,
    ...(opts?.refetchInterval !== undefined && { refetchInterval: opts.refetchInterval }),
  });
}

// ---- Global episodes (cross-dataset) ----

export interface GlobalEpisodeParams {
  dataset_id?: string;
  episode_status?: string;
  proxy_status?: string;
  has_segments?: boolean;
  search?: string;
  page?: number;
  page_size?: number;
}

export function useGlobalEgoEpisodes(params: GlobalEpisodeParams) {
  const qs = new URLSearchParams();
  if (params.dataset_id) qs.set("dataset_id", params.dataset_id);
  if (params.episode_status) qs.set("episode_status", params.episode_status);
  if (params.proxy_status) qs.set("proxy_status", params.proxy_status);
  if (params.has_segments !== undefined) qs.set("has_segments", String(params.has_segments));
  if (params.search) qs.set("search", params.search);
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  const query = qs.toString();

  const filterKey: Record<string, string | undefined> = {
    dataset_id: params.dataset_id,
    episode_status: params.episode_status,
    proxy_status: params.proxy_status,
    has_segments: params.has_segments !== undefined ? String(params.has_segments) : undefined,
    search: params.search,
    page: String(params.page ?? 1),
    page_size: String(params.page_size ?? 50),
  };

  return useQuery<PaginatedEgoEpisodes>({
    queryKey: egoKeys.globalEpisodes(filterKey),
    queryFn: () =>
      apiClient.get<PaginatedEgoEpisodes>(`/api/v1/ego/episodes${query ? `?${query}` : ""}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
}

export function useReviewQueue(datasetId?: string | null, page?: number) {
  const qs = new URLSearchParams();
  if (datasetId) qs.set("dataset_id", datasetId);
  if (page) qs.set("page", String(page));
  const query = qs.toString();

  return useQuery<PaginatedEgoEpisodes>({
    queryKey: egoKeys.reviewQueue(datasetId, page),
    queryFn: () =>
      apiClient.get<PaginatedEgoEpisodes>(`/api/v1/ego/review/queue${query ? `?${query}` : ""}`),
    refetchInterval: 30_000,
  });
}

// ---- Presigned URLs (downloads, external use) ----

interface PresignResponse {
  url: string;
  key: string;
  type: string;
}

export function useEgoPresignedUrl(episodeId: string | null, videoType: "proxy" | "raw" = "proxy") {
  return useQuery<PresignResponse>({
    queryKey: egoKeys.presign(episodeId!, videoType),
    queryFn: () =>
      apiClient.get<PresignResponse>(
        `/api/v1/ego/episodes/${episodeId}/presign?video_type=${videoType}`,
      ),
    enabled: !!episodeId,
    staleTime: 50 * 60 * 1000, // 50 min (URL expires in 60)
  });
}

// ---- Segments ----

export function useEgoSegments(episodeId: string | null) {
  return useQuery<EgoSegment[]>({
    queryKey: egoKeys.segments(episodeId!),
    queryFn: () => apiClient.get<EgoSegment[]>(`/api/v1/ego/episodes/${episodeId}/segments`),
    enabled: !!episodeId,
    refetchInterval: (query) =>
      query.state.data?.some((s) => s.status === "pending") ? 5_000 : false,
  });
}

export function useExtractSegments(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation<EgoSegment[], Error, { intervals: Array<{ start_s: number; end_s: number }> }>({
    mutationFn: (body) =>
      apiClient.post<EgoSegment[]>(
        `/api/v1/ego/episodes/${episodeId}/extract-segments`,
        body,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.segments(episodeId) });
      queryClient.invalidateQueries({ queryKey: egoKeys.episode(episodeId) });
      queryClient.invalidateQueries({ queryKey: egoKeys.stats });
    },
  });
}

// ---- Reject episode ----

export function useRejectEpisode(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation<EgoEpisode, Error, { notes?: string }>({
    mutationFn: (body) =>
      apiClient.post<EgoEpisode>(`/api/v1/ego/episodes/${episodeId}/reject`, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewQueueAll });
      queryClient.invalidateQueries({ queryKey: egoKeys.episode(episodeId) });
      queryClient.invalidateQueries({ queryKey: egoKeys.stats });
    },
  });
}

// ---- Segment output presign ----

export function useSegmentOutputPresign(
  segmentId: string | null,
  outputType: "overlay" | "clean" | "hamer" | "rrd" = "overlay",
  enabled = true,
) {
  return useQuery<PresignResponse>({
    queryKey: ["ego", "segments", segmentId!, "presign", outputType] as const,
    queryFn: () =>
      apiClient.get<PresignResponse>(
        `/api/v1/ego/segments/${segmentId}/presign?output_type=${outputType}`,
      ),
    enabled: !!segmentId && enabled,
    staleTime: 50 * 60 * 1000,
  });
}

// ---- Backfill metadata ----

export function useBackfillMetadata() {
  const queryClient = useQueryClient();
  return useMutation<{ updated: number; failed: number; total: number }, Error, void>({
    mutationFn: () =>
      apiClient.post<{ updated: number; failed: number; total: number }>(
        "/api/v1/ego/backfill-metadata",
        {},
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.all });
      queryClient.invalidateQueries({ queryKey: egoKeys.stats });
    },
  });
}

// ---- Pod management ----

export interface EgoPod {
  id: string;
  name: string;
  status: string;
  component: string;
  uptime_s: number;
  uptime_m: number;
}

export function useLaunchPods() {
  const queryClient = useQueryClient();
  return useMutation<
    { launched: number; failed: number; pods: EgoPod[] },
    Error,
    { component: string; pods: number; workers: number }
  >({
    mutationFn: (body) =>
      apiClient.post<{ launched: number; failed: number; pods: EgoPod[] }>(
        "/api/v1/ego/pods/launch",
        body,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.all });
    },
  });
}

export function useListPods() {
  return useQuery<{ pods: EgoPod[] }>({
    queryKey: [...egoKeys.all, "pods"] as const,
    queryFn: () => apiClient.get<{ pods: EgoPod[] }>("/api/v1/ego/pods"),
    refetchInterval: 10_000,
  });
}

export function useStopPods() {
  const queryClient = useQueryClient();
  return useMutation<{ terminated: number }, Error, { component?: string }>({
    mutationFn: (body) =>
      apiClient.post<{ terminated: number }>("/api/v1/ego/pods/stop", body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.all });
    },
  });
}

// ---- Dataset priority ----

export function useUpdateEgoDatasetPriority() {
  const queryClient = useQueryClient();
  return useMutation<{ updated: number }, Error, { dataset_ids: string[] }>({
    mutationFn: (body) =>
      apiClient.patch<{ updated: number }>("/api/v1/ego/datasets/priority", body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.all });
      queryClient.invalidateQueries({ queryKey: egoKeys.stats });
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewStats });
    },
  });
}

// ---- Stats ----

export function useEgoStats() {
  return useQuery<EgoStats>({
    queryKey: egoKeys.stats,
    queryFn: () => apiClient.get<EgoStats>("/api/v1/ego/stats"),
    staleTime: 60_000,
  });
}

// ---- R2 discovery ----

export interface DiscoverR2Result {
  new_episodes: number;
  new_datasets: number;
  datasets: Array<{ name: string; new_episodes: number }>;
}

export function useDiscoverR2() {
  const queryClient = useQueryClient();
  return useMutation<DiscoverR2Result, Error, void>({
    mutationFn: () => apiClient.post<DiscoverR2Result>("/api/v1/ego/discover-r2", {}),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.all });
      queryClient.invalidateQueries({ queryKey: egoKeys.stats });
    },
  });
}

// ---- Pipeline status ----

export interface PipelineStatus {
  segment_stages: Record<string, number>;
  segment_outputs: {
    has_clean: number;
    has_hamer: number;
    has_rrd: number;
    has_overlay: number;
  };
  requeue_counts?: {
    hamer: number;
    rrd: number;
  };
  job_status_counts: Record<string, number>;
  jobs_last_24h: number;
  recent_errors: Array<{
    id: string;
    episode_id: string;
    pipeline_type: string;
    error_message: string | null;
    updated_at: string | null;
  }>;
}

export function useEgoPipelineStatus() {
  return useQuery<PipelineStatus>({
    queryKey: [...egoKeys.all, "pipeline"] as const,
    queryFn: () => apiClient.get<PipelineStatus>("/api/v1/ego/pipeline/status"),
    refetchInterval: 30_000,
  });
}

// ---- Re-queue segments ----

export function useRequeueSegments() {
  const queryClient = useQueryClient();
  return useMutation<{ stage: string; requeued: number; new_status: string }, Error, { stage: "hamer" | "rrd" }>({
    mutationFn: ({ stage }) =>
      apiClient.post<{ stage: string; requeued: number; new_status: string }>(
        `/api/v1/ego/segments/requeue?stage=${stage}`,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.all });
    },
  });
}

// ---- Showcase access codes ----

export interface ShowcaseAccessCode {
  id: string;
  customer_name: string;
  code_prefix: string;
  code_plaintext: string | null;
  is_active: boolean;
  expires_at: string | null;
  last_used_at: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
  code?: string; // only present on creation response
}

export function useShowcaseAccessCodes() {
  return useQuery<ShowcaseAccessCode[]>({
    queryKey: [...egoKeys.all, "showcase", "access-codes"] as const,
    queryFn: () => apiClient.get<ShowcaseAccessCode[]>("/api/v1/ego/showcase/access-codes?include_inactive=true"),
  });
}

export function useCreateShowcaseAccessCode() {
  const queryClient = useQueryClient();
  return useMutation<ShowcaseAccessCode, Error, { customer_name: string; code?: string; notes?: string }>({
    mutationFn: (body) => apiClient.post<ShowcaseAccessCode>("/api/v1/ego/showcase/access-codes", body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...egoKeys.all, "showcase"] });
    },
  });
}

export function useUpdateShowcaseAccessCode() {
  const queryClient = useQueryClient();
  return useMutation<ShowcaseAccessCode, Error, { accessId: string; is_active?: boolean; notes?: string }>({
    mutationFn: ({ accessId, ...params }) => {
      const qs = new URLSearchParams();
      if (params.is_active !== undefined) qs.set("is_active", String(params.is_active));
      if (params.notes !== undefined) qs.set("notes", params.notes);
      return apiClient.patch<ShowcaseAccessCode>(`/api/v1/ego/showcase/access-codes/${accessId}?${qs.toString()}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...egoKeys.all, "showcase"] });
    },
  });
}

export function useDeleteShowcaseAccessCode() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (accessId) => apiClient.delete(`/api/v1/ego/showcase/access-codes/${accessId}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...egoKeys.all, "showcase"] });
    },
  });
}

// ---- Showcase admin ----

export function useShowcaseTeleopDatasets() {
  return useQuery<AdminTeleopDatasetItem[]>({
    queryKey: [...egoKeys.all, "showcase", "admin", "teleop-datasets"] as const,
    queryFn: () => apiClient.get<AdminTeleopDatasetItem[]>("/api/v1/ego/showcase/admin/teleop-datasets"),
  });
}

export function useShowcaseEgoCatalogSummary() {
  return useQuery<AdminEgoCatalogSummary>({
    queryKey: [...egoKeys.all, "showcase", "admin", "ego-summary"] as const,
    queryFn: () => apiClient.get<AdminEgoCatalogSummary>("/api/v1/ego/showcase/admin/ego-summary"),
  });
}

export function useToggleShowcaseDataset() {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, { taskId: string; datasetId: string; is_showcase: boolean }>({
    mutationFn: ({ taskId, datasetId, is_showcase }) =>
      apiClient.patch(`/api/v1/tasks/${taskId}/dataset/${datasetId}`, { is_showcase }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...egoKeys.all, "showcase", "admin"] });
    },
  });
}

// ---- Standalone segment review ----

export interface ClaimResponse {
  episode: EgoEpisode | null;
  video_url: string | null;
  remaining: number;
}

export function usePreClaimEpisode() {
  const queryClient = useQueryClient();
  return useMutation<ClaimResponse, Error, void>({
    mutationFn: () => apiClient.post<ClaimResponse>("/api/v1/ego/review/pre-claim", {}),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewMyProgress });
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewQueueAll });
    },
  });
}

export function useClaimEpisode() {
  const queryClient = useQueryClient();
  return useMutation<ClaimResponse, Error, void>({
    mutationFn: () => apiClient.post<ClaimResponse>("/api/v1/ego/review/claim", {}),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewMyProgress });
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewQueueAll });
    },
  });
}

export function useSaveReviewSegments() {
  const queryClient = useQueryClient();
  return useMutation<
    { segments_created: number; episode_id: string },
    Error,
    { episodeId: string; intervals: Array<{ start_s: number; end_s: number }> }
  >({
    mutationFn: ({ episodeId, intervals }) =>
      apiClient.post<{ segments_created: number; episode_id: string }>(
        `/api/v1/ego/review/${episodeId}/save`,
        { intervals },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewMyProgress });
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewQueueAll });
      queryClient.invalidateQueries({ queryKey: egoKeys.stats });
    },
  });
}

export function useRejectReviewEpisode() {
  const queryClient = useQueryClient();
  return useMutation<
    { episode_id: string; status: string },
    Error,
    { episodeId: string; notes?: string }
  >({
    mutationFn: ({ episodeId, notes }) =>
      apiClient.post<{ episode_id: string; status: string }>(
        `/api/v1/ego/review/${episodeId}/reject`,
        { notes },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewMyProgress });
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewQueueAll });
      queryClient.invalidateQueries({ queryKey: egoKeys.stats });
    },
  });
}

export interface ReviewerStat {
  reviewer_id: string;
  display_name: string;
  email: string;
  passed: number;
  rejected: number;
  total: number;
  segments_created: number;
  first_review: string | null;
  last_review: string | null;
  today_total: number;
  today_segments: number;
  avg_seconds_per_episode: number | null;
  today_episodes_per_hour: number | null;
}

export interface MyReviewProgress {
  passed: number;
  rejected: number;
  total_reviewed: number;
  segments_created: number;
  remaining: number;
  today_reviewed: number;
  today_passed: number;
  today_rejected: number;
  today_segments: number;
  avg_seconds_per_episode: number | null;
  today_avg_seconds_per_episode: number | null;
  today_episodes_per_hour: number | null;
}

export function useMyReviewProgress() {
  return useQuery<MyReviewProgress>({
    queryKey: egoKeys.reviewMyProgress,
    queryFn: () => apiClient.get<MyReviewProgress>("/api/v1/ego/review/my-progress"),
    refetchInterval: 30_000,
  });
}

export function useReviewerStats() {
  return useQuery<{ reviewers: ReviewerStat[]; remaining: number }>({
    queryKey: egoKeys.reviewStats,
    queryFn: () =>
      apiClient.get<{ reviewers: ReviewerStat[]; remaining: number }>("/api/v1/ego/review/stats"),
    refetchInterval: 30_000,
  });
}
