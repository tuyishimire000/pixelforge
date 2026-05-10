import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";

export interface MyStats {
  episodes: {
    total: number;
    today: number;
    this_week: number;
    discarded: number;
  };
  duration: {
    average_secs: number;
    total_secs: number;
  };
  qc: {
    total: number;
    passed: number;
    pass_rate: number;
  };
  assignments: number;
}

export interface AssignmentTask {
  name: string;
  description: string | null;
  setup_notes: string | null;
  objects_list: string[] | null;
  expected_action_sequence: string[] | null;
  robot_config: Record<string, unknown> | null;
}

export interface MyAssignment {
  id: string;
  name: string | null;
  status: string;
  target_episodes: number;
  completed_episodes: number;
  discarded_episodes: number;
  priority: number | null;
  due_date: string | null;
  created_at: string | null;
  task: AssignmentTask;
}

export interface QcDetail {
  status: string;
  alignment_score: number | null;
  notes: string | null;
  manifest_verified: boolean | null;
  hz_variance: number | null;
  dropped_frames: number | null;
  frozen_frame_count: number | null;
  mean_jerk: number | null;
  max_jerk: number | null;
  mean_action_norm: number | null;
  max_action_norm: number | null;
  idle_frame_count: number | null;
  duration_zscore: number | null;
  video_frame_aligned: boolean | null;
  reviewed_at: string | null;
}

export interface MyEpisode {
  id: string;
  episode_index: number;
  collection_id: string;
  status: string;
  duration_secs: number | null;
  created_at: string | null;
  qc: QcDetail | null;
}

export interface MyQcAssignmentSummary {
  collection_id: string;
  collection_name: string | null;
  task_name: string;
  total_assigned: number;
  reviewed_count: number;
  pending_count: number;
}

const meKeys = {
  stats: ["me", "stats"] as const,
  assignments: ["me", "assignments"] as const,
  qcAssignments: ["me", "qc-assignments"] as const,
  episodes: (collectionId?: string) =>
    ["me", "episodes", collectionId] as const,
};

export function useMyStats() {
  return useQuery<MyStats>({
    queryKey: meKeys.stats,
    queryFn: () => apiClient.get<MyStats>("/api/v1/me/stats"),
  });
}

export function useMyAssignments() {
  return useQuery<MyAssignment[]>({
    queryKey: meKeys.assignments,
    queryFn: () => apiClient.get<MyAssignment[]>("/api/v1/me/assignments"),
  });
}

export function useMyQcAssignmentsDashboard() {
  return useQuery<MyQcAssignmentSummary[]>({
    queryKey: meKeys.qcAssignments,
    queryFn: () =>
      apiClient.get<MyQcAssignmentSummary[]>("/api/v1/me/qc-assignments"),
    refetchInterval: 30_000,
  });
}

export function useMyEpisodes(collectionId?: string) {
  return useQuery<MyEpisode[]>({
    queryKey: meKeys.episodes(collectionId),
    queryFn: () => {
      const params = collectionId ? `?collection_id=${collectionId}` : "";
      return apiClient.get<MyEpisode[]>(`/api/v1/me/episodes${params}`);
    },
  });
}

export function useStartAssignment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (collectionId: string) =>
      apiClient.post(`/api/v1/me/assignments/${collectionId}/start`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: meKeys.assignments });
      qc.invalidateQueries({ queryKey: meKeys.stats });
    },
  });
}

export function usePauseAssignment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (collectionId: string) =>
      apiClient.post(`/api/v1/me/assignments/${collectionId}/pause`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: meKeys.assignments });
      qc.invalidateQueries({ queryKey: meKeys.stats });
    },
  });
}

export function useResumeAssignment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (collectionId: string) =>
      apiClient.post(`/api/v1/me/assignments/${collectionId}/resume`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: meKeys.assignments });
      qc.invalidateQueries({ queryKey: meKeys.stats });
    },
  });
}

export function useCompleteAssignment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (collectionId: string) =>
      apiClient.post(`/api/v1/me/assignments/${collectionId}/complete`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: meKeys.assignments });
      qc.invalidateQueries({ queryKey: meKeys.stats });
    },
  });
}

