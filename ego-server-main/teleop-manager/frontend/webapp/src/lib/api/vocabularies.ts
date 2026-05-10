// TanStack Query hooks for vocabulary CRUD.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Vocabulary, TaskVocabulary, VocabularyLabel } from "@/lib/types";

// ---- Query key factory ----

const vocabularyKeys = {
  all: ["vocabularies"] as const,
  detail: (id: string) => ["vocabularies", id] as const,
  forTask: (taskId: string) => ["vocabularies", "task", taskId] as const,
  labelsForTask: (taskId: string) => ["vocabularies", "task", taskId, "labels"] as const,
};

// ---- Queries ----

export function useVocabularies(includeArchived?: boolean) {
  const params = new URLSearchParams();
  if (includeArchived) params.set("include_archived", "true");
  const qs = params.toString();
  const url = qs ? `/api/v1/vocabularies?${qs}` : "/api/v1/vocabularies";

  return useQuery<Vocabulary[]>({
    queryKey: [...vocabularyKeys.all, includeArchived ?? false],
    queryFn: () => apiClient.get<Vocabulary[]>(url),
  });
}

export function useVocabulary(id: string | null) {
  return useQuery<Vocabulary>({
    queryKey: vocabularyKeys.detail(id!),
    queryFn: () => apiClient.get<Vocabulary>(`/api/v1/vocabularies/${id}`),
    enabled: !!id,
  });
}

export function useTaskVocabularies(taskId: string | null) {
  return useQuery<TaskVocabulary[]>({
    queryKey: vocabularyKeys.forTask(taskId!),
    queryFn: () =>
      apiClient.get<TaskVocabulary[]>(`/api/v1/vocabularies/tasks/${taskId}/vocabularies`),
    enabled: !!taskId,
  });
}

export function useTaskLabels(taskId: string | null) {
  return useQuery<VocabularyLabel[]>({
    queryKey: vocabularyKeys.labelsForTask(taskId!),
    queryFn: () =>
      apiClient.get<VocabularyLabel[]>(`/api/v1/vocabularies/tasks/${taskId}/labels`),
    enabled: !!taskId,
  });
}

// ---- Mutations ----

interface CreateVocabularyPayload {
  name: string;
  description?: string | null;
  labels?: VocabularyLabel[];
  groups?: Array<{ id: string; name: string; order: number }>;
}

export function useCreateVocabulary() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateVocabularyPayload) =>
      apiClient.post<Vocabulary>("/api/v1/vocabularies", body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.all });
    },
  });
}

interface UpdateVocabularyPayload {
  id: string;
  name?: string;
  description?: string | null;
  labels?: VocabularyLabel[];
  groups?: Array<{ id: string; name: string; order: number }>;
}

export function useUpdateVocabulary() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: UpdateVocabularyPayload) =>
      apiClient.patch<Vocabulary>(`/api/v1/vocabularies/${id}`, body),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.all });
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.detail(variables.id) });
    },
  });
}

export function useArchiveVocabulary() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      apiClient.delete(`/api/v1/vocabularies/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.all });
    },
  });
}

interface LinkVocabularyPayload {
  taskId: string;
  vocabularyId: string;
  extraLabels?: VocabularyLabel[];
}

export function useLinkVocabularyToTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ taskId, vocabularyId, extraLabels }: LinkVocabularyPayload) =>
      apiClient.post<TaskVocabulary>(
        `/api/v1/vocabularies/tasks/${taskId}/vocabularies`,
        { vocabulary_id: vocabularyId, extra_labels: extraLabels },
      ),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.forTask(variables.taskId) });
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.labelsForTask(variables.taskId) });
    },
  });
}

interface UnlinkVocabularyPayload {
  taskId: string;
  vocabularyId: string;
}

export function useUnlinkVocabularyFromTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ taskId, vocabularyId }: UnlinkVocabularyPayload) =>
      apiClient.delete(
        `/api/v1/vocabularies/tasks/${taskId}/vocabularies/${vocabularyId}`,
      ),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.forTask(variables.taskId) });
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.labelsForTask(variables.taskId) });
    },
  });
}

export interface GenerateVocabularyPayload {
  taskId: string;
  maxExtraPrimitives?: number;
  maxLabels?: number;
}

export function useGenerateTaskVocabulary() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ taskId, maxExtraPrimitives, maxLabels }: GenerateVocabularyPayload) =>
      apiClient.post(
        `/api/v1/vocabularies/tasks/${taskId}/generate`,
        {
          max_extra_primitives: maxExtraPrimitives,
          max_labels: maxLabels,
        },
      ),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.forTask(variables.taskId) });
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.labelsForTask(variables.taskId) });
      queryClient.invalidateQueries({ queryKey: vocabularyKeys.all });
    },
  });
}
