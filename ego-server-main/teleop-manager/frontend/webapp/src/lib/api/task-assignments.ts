// TanStack Query hooks for task-level assignment configuration and assignee pool.
// Extracted from assignment-config.tsx for reuse across overview and annotation tabs.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";

// ---- Types ----

export interface AssignmentConfig {
  strategy: string;
  auto_distribute: boolean;
  auto_pipeline: boolean;
  self_review_prevention: boolean;
  max_concurrent_per_user: number | null;
  eligible_roles: string[];
}

export interface Assignee {
  id: string;
  display_name: string;
  email: string;
  role: string;
  total_assigned: number;
  completed_count: number;
  in_progress_count: number;
}

// ---- Hooks ----

export function useAssignmentConfig(taskId: string) {
  return useQuery<AssignmentConfig>({
    queryKey: ["tasks", taskId, "assignment-config"],
    queryFn: () =>
      apiClient.get<AssignmentConfig>(
        `/api/v1/tasks/${taskId}/assignment-config`,
      ),
  });
}

export function useUpdateAssignmentConfig(taskId: string) {
  const queryClient = useQueryClient();
  return useMutation<AssignmentConfig, Error, Partial<AssignmentConfig>>({
    mutationFn: (body) =>
      apiClient.patch<AssignmentConfig>(
        `/api/v1/tasks/${taskId}/assignment-config`,
        body,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["tasks", taskId, "assignment-config"],
      });
    },
  });
}

export function useTaskAssignees(taskId: string) {
  return useQuery<{ assignees: Assignee[] }>({
    queryKey: ["tasks", taskId, "assignees"],
    queryFn: () =>
      apiClient.get<{ assignees: Assignee[] }>(
        `/api/v1/tasks/${taskId}/assignees`,
      ),
  });
}

export function useSetTaskAssignees(taskId: string) {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, string[]>({
    mutationFn: (assigneeIds) =>
      apiClient.put(`/api/v1/tasks/${taskId}/assignees`, {
        assignee_ids: assigneeIds,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["tasks", taskId, "assignees"],
      });
    },
  });
}
