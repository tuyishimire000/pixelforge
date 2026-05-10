// TanStack Query hooks for annotation assignment operations.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type {
  AnnotationAssignment,
  AnnotatorQueueGroup,
  AnnotateDistributeResponse,
  ReviewQueueItem,
} from "@/lib/types";

// ---- Query key factory ----

export const assignmentKeys = {
  all: ["annotation-assignments"] as const,
  myQueue: ["annotation-assignments", "my-queue"] as const,
  nextForTask: (taskId: string) => ["annotation-assignments", "next", taskId] as const,
  reviewQueue: ["annotation-assignments", "review"] as const,
};

// ---- Filter types ----

interface AssignmentFilter {
  task_id?: string;
  annotator_id?: string;
  status?: string;
  page?: number;
  per_page?: number;
}

// ---- Hooks ----

/** List assignments with optional filters (manager dashboard). */
export function useAnnotationAssignments(filter?: AssignmentFilter) {
  const params = new URLSearchParams();
  if (filter?.task_id) params.set("task_id", filter.task_id);
  if (filter?.annotator_id) params.set("annotator_id", filter.annotator_id);
  if (filter?.status) params.set("status", filter.status);
  if (filter?.page) params.set("page", String(filter.page));
  if (filter?.per_page) params.set("per_page", String(filter.per_page));
  const qs = params.toString();
  const url = qs
    ? `/api/v1/annotation-assignments?${qs}`
    : "/api/v1/annotation-assignments";

  return useQuery<AnnotationAssignment[]>({
    queryKey: [...assignmentKeys.all, filter ?? {}],
    queryFn: () => apiClient.get<AnnotationAssignment[]>(url),
  });
}

/** Annotator's personal queue grouped by task. */
export function useMyAnnotationQueue() {
  return useQuery<AnnotatorQueueGroup[]>({
    queryKey: assignmentKeys.myQueue,
    queryFn: () =>
      apiClient.get<AnnotatorQueueGroup[]>(
        "/api/v1/annotation-assignments/my/queue",
      ),
    refetchInterval: 30_000,
  });
}

/** Next unfinished assignment for auto-advance after submit. */
export function useNextAssignment(taskId: string | null) {
  return useQuery<AnnotationAssignment>({
    queryKey: assignmentKeys.nextForTask(taskId!),
    queryFn: () =>
      apiClient.get<AnnotationAssignment>(
        `/api/v1/annotation-assignments/my/next/${taskId}`,
      ),
    enabled: !!taskId,
  });
}

/** Round-robin distribute episodes to annotators. */
export function useDistributeAnnotations() {
  const queryClient = useQueryClient();
  return useMutation<
    AnnotateDistributeResponse,
    Error,
    { episode_ids: string[]; annotator_ids: string[] }
  >({
    mutationFn: (body) =>
      apiClient.post<AnnotateDistributeResponse>(
        "/api/v1/annotation-assignments/distribute",
        body,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
      queryClient.invalidateQueries({ queryKey: assignmentKeys.myQueue });
    },
  });
}

/** Create a single annotation assignment. */
export function useCreateAssignment() {
  const queryClient = useQueryClient();
  return useMutation<
    AnnotationAssignment,
    Error,
    { episode_id: string; task_id: string; annotator_id: string }
  >({
    mutationFn: (body) =>
      apiClient.post<AnnotationAssignment>(
        "/api/v1/annotation-assignments",
        body,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
    },
  });
}

/** Update an assignment (status transition, rejection notes). */
export function useUpdateAssignment() {
  const queryClient = useQueryClient();
  return useMutation<
    AnnotationAssignment,
    Error,
    { id: string; status?: string; rejection_notes?: string }
  >({
    mutationFn: ({ id, ...body }) =>
      apiClient.patch<AnnotationAssignment>(
        `/api/v1/annotation-assignments/${id}`,
        body,
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
      queryClient.invalidateQueries({ queryKey: assignmentKeys.myQueue });
      queryClient.invalidateQueries({ queryKey: assignmentKeys.reviewQueue });
    },
  });
}

/** Reassign an assignment to a different annotator. */
export function useReassignAssignment() {
  const queryClient = useQueryClient();
  return useMutation<
    AnnotationAssignment,
    Error,
    { id: string; annotator_id: string }
  >({
    mutationFn: ({ id, annotator_id }) =>
      apiClient.patch<AnnotationAssignment>(
        `/api/v1/annotation-assignments/${id}/reassign`,
        { annotator_id },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
    },
  });
}

/** Delete (unassign) an assignment. */
export function useDeleteAssignment() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) =>
      apiClient.del(`/api/v1/annotation-assignments/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: assignmentKeys.all });
    },
  });
}

/** Per-annotator stats for managers. */
export function useAnnotatorStats() {
  return useQuery<
    Array<{
      annotator_id: string;
      display_name: string;
      email: string;
      completion_count: number;
      rejection_count: number;
      in_progress_count: number;
      average_turnaround_hours: number | null;
    }>
  >({
    queryKey: [...assignmentKeys.all, "annotator-stats"],
    queryFn: () =>
      apiClient.get("/api/v1/annotation-assignments/stats/annotators"),
    refetchInterval: 30_000,
  });
}

/** Manager review queue: submitted assignments awaiting review. */
export function useReviewQueue(enabled = true) {
  return useQuery<ReviewQueueItem[]>({
    queryKey: assignmentKeys.reviewQueue,
    queryFn: () =>
      apiClient.get<ReviewQueueItem[]>(
        "/api/v1/annotation-assignments/review/queue",
      ),
    enabled,
    refetchInterval: 30_000,
  });
}
