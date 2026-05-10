// TanStack Query hooks for task CRUD operations.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Task, TaskStats, TaskReviewer } from "@/lib/types";

// ---- Query keys ----

const taskKeys = {
  all: ["tasks"] as const,
  detail: (id: string) => ["tasks", id] as const,
  stats: (id: string) => ["tasks", id, "stats"] as const,
  reviewers: (id: string) => ["tasks", id, "reviewers"] as const,
};

// ---- Create schema (matches API TaskCreate) ----

export interface TaskCreatePayload {
  name: string;
  description?: string | null;
  task_type?: string;
  objects_list?: string[] | null;
  expected_action_sequence?: string[] | null;
  setup_notes?: string | null;
  robot_config?: Record<string, unknown> | null;
  qc_config?: Record<string, unknown> | null;
  model_id?: string | null;
  eval_criteria?: Record<string, unknown> | null;
}

export interface TaskUpdatePayload {
  name?: string | null;
  description?: string | null;
  task_type?: string | null;
  objects_list?: string[] | null;
  expected_action_sequence?: string[] | null;
  setup_notes?: string | null;
  robot_config?: Record<string, unknown> | null;
  model_id?: string | null;
  eval_criteria?: Record<string, unknown> | null;
}

// ---- Hooks ----

export function useTasks() {
  return useQuery<Task[]>({
    queryKey: taskKeys.all,
    queryFn: () => apiClient.get<Task[]>("/api/v1/tasks"),
  });
}

export function useTask(id: string | null) {
  return useQuery<Task>({
    queryKey: taskKeys.detail(id!),
    queryFn: () => apiClient.get<Task>(`/api/v1/tasks/${id}`),
    enabled: !!id,
  });
}

export function useTaskStats(id: string | undefined) {
  return useQuery<TaskStats>({
    queryKey: taskKeys.stats(id!),
    queryFn: () => apiClient.get<TaskStats>(`/api/v1/tasks/${id}/stats`),
    enabled: !!id,
  });
}

export function useCreateTask() {
  const queryClient = useQueryClient();
  return useMutation<Task, Error, TaskCreatePayload>({
    mutationFn: (payload) => apiClient.post<Task>("/api/v1/tasks", payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useUpdateTask() {
  const queryClient = useQueryClient();
  return useMutation<Task, Error, { id: string; payload: TaskUpdatePayload }>({
    mutationFn: ({ id, payload }) =>
      apiClient.patch<Task>(`/api/v1/tasks/${id}`, payload),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
      queryClient.invalidateQueries({ queryKey: taskKeys.detail(variables.id) });
      queryClient.invalidateQueries({ queryKey: taskKeys.stats(variables.id) });
    },
  });
}

export function useArchiveTask() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/tasks/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useRestoreTask() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.post(`/api/v1/tasks/${id}/restore`),
    onSuccess: (_data, id) => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
      queryClient.invalidateQueries({ queryKey: taskKeys.detail(id) });
    },
  });
}

export function useArchivedTasks() {
  return useQuery<Task[]>({
    queryKey: [...taskKeys.all, "archived"],
    queryFn: () =>
      apiClient.get<Task[]>("/api/v1/tasks?include_archived=true"),
  });
}

export interface ConfigChangeEntry {
  id: string;
  changed_by: string | null;
  change_summary: string;
  created_at: string;
}

export function useTaskConfigHistory(taskId: string | undefined) {
  return useQuery<ConfigChangeEntry[]>({
    queryKey: ["tasks", taskId, "config-history"],
    queryFn: () => apiClient.get<ConfigChangeEntry[]>(`/api/v1/tasks/${taskId}/config-history`),
    enabled: !!taskId,
  });
}

export function useTaskStationCompatibility(
  taskId: string | undefined,
  stationId: string | undefined,
) {
  return useQuery<Array<{ level: string; field: string; message: string }>>({
    queryKey: ["tasks", taskId, "compatibility", stationId],
    queryFn: () =>
      apiClient.get(`/api/v1/tasks/${taskId}/compatibility/${stationId}`),
    enabled: !!taskId && !!stationId,
  });
}

// ---- QC Reviewer management ----

export function useTaskReviewers(taskId: string | undefined) {
  return useQuery<{ reviewers: TaskReviewer[] }>({
    queryKey: taskKeys.reviewers(taskId!),
    queryFn: () =>
      apiClient.get<{ reviewers: TaskReviewer[] }>(
        `/api/v1/tasks/${taskId}/reviewers`,
      ),
    enabled: !!taskId,
  });
}

export function useSetTaskReviewers() {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, { taskId: string; reviewerIds: string[] }>({
    mutationFn: ({ taskId, reviewerIds }) =>
      apiClient.put(`/api/v1/tasks/${taskId}/reviewers`, {
        reviewer_ids: reviewerIds,
      }),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({
        queryKey: taskKeys.reviewers(variables.taskId),
      });
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
    },
  });
}

export function useRemoveTaskReviewer() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, { taskId: string; userId: string }>({
    mutationFn: ({ taskId, userId }) =>
      apiClient.del(`/api/v1/tasks/${taskId}/reviewers/${userId}`),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({
        queryKey: taskKeys.reviewers(variables.taskId),
      });
      queryClient.invalidateQueries({ queryKey: ["qc-queue"] });
    },
  });
}
