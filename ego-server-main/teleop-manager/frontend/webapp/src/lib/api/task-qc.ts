// TanStack Query hooks for task-level QC reviewer pool and distribution.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";

// ---- Types ----

export interface QcReviewer {
  id: string;
  display_name: string;
  email: string;
  role: string;
  total_assigned: number;
  reviewed_count: number;
}

interface QcReviewersResponse {
  reviewers: QcReviewer[];
}

interface DistributeQcResult {
  total_distributed: number;
  total_skipped: number;
  total_unassignable: number;
  assignments: { reviewer_id: string; reviewer_name: string; assigned_count: number }[];
  message?: string;
}

// ---- Hooks ----

export function useTaskQcReviewers(taskId: string | null) {
  return useQuery<QcReviewersResponse>({
    queryKey: ["tasks", taskId, "qc-reviewers"],
    queryFn: () => apiClient.get<QcReviewersResponse>(`/api/v1/tasks/${taskId}/qc-reviewers`),
    enabled: !!taskId,
  });
}

export function useSetTaskQcReviewers(taskId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reviewerIds: string[]) =>
      apiClient.put(`/api/v1/tasks/${taskId}/qc-reviewers`, { reviewer_ids: reviewerIds }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["tasks", taskId, "qc-reviewers"] });
    },
  });
}

export function useDistributeQcReviews(taskId: string) {
  const queryClient = useQueryClient();
  return useMutation<DistributeQcResult>({
    mutationFn: () =>
      apiClient.post<DistributeQcResult>(`/api/v1/tasks/${taskId}/distribute-qc-reviews`, {}),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["tasks", taskId, "qc-reviewers"] });
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
      queryClient.invalidateQueries({ queryKey: ["qc-task-summary"] });
    },
  });
}
