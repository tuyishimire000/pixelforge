// TanStack Query hooks for task dataset aggregation.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient, ApiError } from "@/lib/api-client";
import type { TaskDataset, TaskDatasetListItem } from "@/lib/types";

// ---- Query keys ----

export const taskDatasetKeys = {
  all: ["datasets"] as const,
  dataset: (taskId: string) => ["tasks", taskId, "dataset"] as const,
};

// ---- Hooks ----

/** List all task datasets (management page). */
export function useAllDatasets() {
  return useQuery<TaskDatasetListItem[]>({
    queryKey: taskDatasetKeys.all,
    queryFn: () => apiClient.get<TaskDatasetListItem[]>("/api/v1/tasks/datasets"),
  });
}

/** Fetch latest dataset for a task. Auto-polls every 2s while status is "building". */
export function useTaskDataset(taskId: string | undefined) {
  return useQuery<TaskDataset | null>({
    queryKey: taskDatasetKeys.dataset(taskId!),
    queryFn: async () => {
      try {
        return await apiClient.get<TaskDataset>(`/api/v1/tasks/${taskId}/dataset`);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          return null;
        }
        throw err;
      }
    },
    enabled: !!taskId,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "building" || status === "syncing" || status === "queued" ? 2000 : false;
    },
  });
}

/** Trigger dataset aggregation for a task. Omit qcFilter to use server default (approved_only). */
export function useAggregateDataset() {
  const queryClient = useQueryClient();
  return useMutation<TaskDataset, Error, { taskId: string; qcFilter?: string }>({
    mutationFn: ({ taskId, qcFilter }) => {
      const body: Record<string, unknown> = {};
      if (qcFilter !== undefined) body.qc_filter = qcFilter;
      return apiClient.post<TaskDataset>(`/api/v1/tasks/${taskId}/aggregate`, body);
    },
    onSuccess: (_, { taskId }) => {
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.dataset(taskId) });
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.all });
    },
  });
}

/** Toggle is_showcase on a task dataset. */
export function useUpdateTaskDataset() {
  const queryClient = useQueryClient();
  return useMutation<
    TaskDataset,
    Error,
    { taskId: string; datasetId: string; is_showcase: boolean }
  >({
    mutationFn: ({ taskId, datasetId, is_showcase }) =>
      apiClient.patch<TaskDataset>(
        `/api/v1/tasks/${taskId}/dataset/${datasetId}`,
        { is_showcase },
      ),
    onSuccess: (_, { taskId }) => {
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.dataset(taskId) });
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.all });
    },
  });
}

/** Batch aggregate multiple tasks. Omit qcFilter to use server default (approved_only). */
export function useBatchAggregate() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, { taskIds: string[]; qcFilter?: string }>({
    mutationFn: async ({ taskIds, qcFilter }) => {
      const body: Record<string, unknown> = {};
      if (qcFilter !== undefined) body.qc_filter = qcFilter;
      const results = await Promise.allSettled(
        taskIds.map((taskId) =>
          apiClient.post(`/api/v1/tasks/${taskId}/aggregate`, body),
        ),
      );
      const failures = results.filter((r) => r.status === "rejected");
      if (failures.length > 0) {
        throw new Error(`${failures.length} of ${taskIds.length} failed`);
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.all });
    },
  });
}

/** Batch delete multiple datasets. */
export function useBatchDeleteDatasets() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, { taskId: string; datasetId: string }[]>({
    mutationFn: async (items) => {
      const results = await Promise.allSettled(
        items.map(({ taskId, datasetId }) =>
          apiClient.delete(`/api/v1/tasks/${taskId}/dataset/${datasetId}`),
        ),
      );
      const failures = results.filter((r) => r.status === "rejected");
      if (failures.length > 0) {
        throw new Error(`${failures.length} of ${items.length} failed`);
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.all });
    },
  });
}

/** Delete a task dataset. */
export function useDeleteDataset() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, { taskId: string; datasetId: string }>({
    mutationFn: ({ taskId, datasetId }) =>
      apiClient.delete(`/api/v1/tasks/${taskId}/dataset/${datasetId}`),
    onSuccess: (_, { taskId }) => {
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.dataset(taskId) });
      queryClient.invalidateQueries({ queryKey: taskDatasetKeys.all });
    },
  });
}
