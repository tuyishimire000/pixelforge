// TanStack Query hooks for model CRUD operations.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Model } from "@/lib/types";

// ---- Query keys ----

const modelKeys = {
  all: ["models"] as const,
  detail: (id: string) => ["models", id] as const,
  forStation: (stationId: string) => ["models", "for-station", stationId] as const,
};

// ---- Hooks ----

export function useModels() {
  return useQuery<Model[]>({
    queryKey: modelKeys.all,
    queryFn: () => apiClient.get<Model[]>("/api/v1/models"),
  });
}

export function useModel(id: string | null) {
  return useQuery<Model>({
    queryKey: modelKeys.detail(id!),
    queryFn: () => apiClient.get<Model>(`/api/v1/models/${id}`),
    enabled: !!id,
  });
}

export function useModelsForStation(stationId: string | null) {
  return useQuery<Model[]>({
    queryKey: modelKeys.forStation(stationId!),
    queryFn: () => apiClient.get<Model[]>(`/api/v1/models/for-station/${stationId}`),
    enabled: !!stationId,
  });
}

export function useCreateModel() {
  const queryClient = useQueryClient();
  return useMutation<Model, Error, Partial<Model>>({
    mutationFn: (data) => apiClient.post<Model>("/api/v1/models", data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: modelKeys.all });
    },
  });
}

export function useUpdateModel() {
  const queryClient = useQueryClient();
  return useMutation<Model, Error, { id: string; data: Partial<Model> }>({
    mutationFn: ({ id, data }) => apiClient.patch<Model>(`/api/v1/models/${id}`, data),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: modelKeys.all });
      queryClient.invalidateQueries({ queryKey: modelKeys.detail(variables.id) });
    },
  });
}

export function useDeleteModel() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/models/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: modelKeys.all });
    },
  });
}
