// TanStack Query hooks for dataset analytics endpoints.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";

// ---- Types ----

export interface HistogramBin {
  bin_start: number;
  bin_end: number;
  count: number;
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

export interface MetricDistribution {
  stats: QcMetricStats;
  histogram: HistogramBin[];
}

export interface DatasetOverviewResponse {
  dataset_id: string;
  dataset_status: string;
  episode_count: number;
  episodes_with_qc: number;
  qc_status_counts: Record<string, number>;
  duration: MetricDistribution | null;
  hz_variance: MetricDistribution | null;
  alignment_score: MetricDistribution | null;
  mean_jerk: MetricDistribution | null;
  mean_action_norm: MetricDistribution | null;
  dropped_frames: MetricDistribution | null;
  frozen_frame_count: MetricDistribution | null;
  idle_frame_count: MetricDistribution | null;
  start_states: number[][] | null;
  end_states: number[][] | null;
}

export interface EpisodeMetricsRow {
  episode_id: string;
  episode_index: number;
  dataset_index: number;
  collection_name: string | null;
  operator_name: string | null;
  duration_secs: number;
  qc_status: string | null;
  hz_variance: number | null;
  alignment_score: number | null;
  mean_jerk: number | null;
  mean_action_norm: number | null;
  frozen_frame_count: number | null;
  idle_frame_count: number | null;
  recorded_at: string | null;
}

export interface OperatorAggregate {
  operator_name: string;
  episode_count: number;
  mean_duration: number;
  mean_jerk: number | null;
  mean_alignment: number | null;
  approved_count: number;
  rejected_count: number;
}

export interface DatasetEpisodesResponse {
  dataset_id: string;
  total_count: number;
  episodes: EpisodeMetricsRow[];
  operators: OperatorAggregate[];
}

export interface AutocorrelationDimension {
  dimension_index: number;
  lags: number[];
  values: number[];
}

export interface VarianceDimension {
  dimension_index: number;
  mean_variance: number;
}

export interface PcaPoint {
  episode_index: number;
  x: number;
  y: number;
}

export interface DatasetInsightsResponse {
  dataset_id: string;
  status: "not_computed" | "computing" | "ready" | "failed";
  action_autocorrelation: AutocorrelationDimension[] | null;
  state_autocorrelation: AutocorrelationDimension[] | null;
  action_variance: VarianceDimension[] | null;
  state_variance: VarianceDimension[] | null;
  pca_start_states: PcaPoint[] | null;
  pca_end_states: PcaPoint[] | null;
  pca_explained_variance: number[] | null;
  error_message: string | null;
}

// ---- Query keys ----

export const datasetAnalyticsKeys = {
  overview: (datasetId: string) =>
    ["datasets", datasetId, "analytics"] as const,
  episodes: (datasetId: string) =>
    ["datasets", datasetId, "episodes-analytics"] as const,
  insights: (datasetId: string) =>
    ["datasets", datasetId, "insights"] as const,
};

// ---- Hooks ----

/** Fetch dataset-level overview with metric distributions. */
export function useDatasetOverview(datasetId: string | null) {
  return useQuery<DatasetOverviewResponse>({
    queryKey: datasetAnalyticsKeys.overview(datasetId!),
    queryFn: () =>
      apiClient.get<DatasetOverviewResponse>(
        `/api/v1/dataset-analytics/${datasetId}/overview`,
      ),
    enabled: !!datasetId,
    staleTime: 30_000,
  });
}

/** Fetch per-episode metrics and operator aggregates. */
export function useDatasetEpisodes(datasetId: string | null) {
  return useQuery<DatasetEpisodesResponse>({
    queryKey: datasetAnalyticsKeys.episodes(datasetId!),
    queryFn: () =>
      apiClient.get<DatasetEpisodesResponse>(
        `/api/v1/dataset-analytics/${datasetId}/episodes`,
      ),
    enabled: !!datasetId,
    staleTime: 30_000,
  });
}

/** Fetch advanced insights (autocorrelation, PCA, variance). Auto-polls while computing. */
export function useDatasetInsights(datasetId: string | null) {
  return useQuery<DatasetInsightsResponse>({
    queryKey: datasetAnalyticsKeys.insights(datasetId!),
    queryFn: () =>
      apiClient.get<DatasetInsightsResponse>(
        `/api/v1/dataset-analytics/${datasetId}/insights`,
      ),
    enabled: !!datasetId,
    staleTime: 30_000,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "computing" ? 3000 : false;
    },
  });
}

/** Trigger insight computation for a dataset. */
export function useComputeInsights() {
  const queryClient = useQueryClient();
  return useMutation<DatasetInsightsResponse, Error, { datasetId: string }>({
    mutationFn: ({ datasetId }) =>
      apiClient.post<DatasetInsightsResponse>(
        `/api/v1/dataset-analytics/${datasetId}/insights/compute`,
      ),
    onSuccess: (_, { datasetId }) => {
      queryClient.invalidateQueries({
        queryKey: datasetAnalyticsKeys.insights(datasetId),
      });
    },
  });
}
