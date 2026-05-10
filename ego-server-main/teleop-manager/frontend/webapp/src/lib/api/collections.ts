// TanStack Query hooks for collections, tasks, users, and stations.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Collection, Episode, Task, User, Station } from "@/lib/types";

// ---- Collections ----

export function useCollections(includeArchived = false) {
  return useQuery<Collection[]>({
    queryKey: ["collections", { includeArchived }],
    queryFn: () =>
      apiClient.get<Collection[]>(
        `/api/v1/collections${includeArchived ? "?include_archived=true" : ""}`,
      ),
  });
}

export function useCollection(id: string | null) {
  return useQuery<Collection>({
    queryKey: ["collections", id],
    queryFn: () => apiClient.get<Collection>(`/api/v1/collections/${id}`),
    enabled: !!id,
  });
}

export function useCreateCollection() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      task_id: string;
      name?: string;
      target_episodes: number;
      priority?: number;
      due_date?: string;
    }) => apiClient.post<Collection>("/api/v1/collections", body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
}

export function useUpdateCollection() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: string;
      status?: string;
      assigned_operator_id?: string | null;
      assigned_station_id?: string | null;
      name?: string;
      target_episodes?: number;
      priority?: number;
      due_date?: string | null;
    }) => apiClient.patch<Collection>(`/api/v1/collections/${id}`, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
}

export function useAssignOperators() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      collectionId,
      operatorIds,
    }: {
      collectionId: string;
      operatorIds: string[];
    }) =>
      apiClient.post(`/api/v1/collections/${collectionId}/operators`, {
        operator_ids: operatorIds,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
}

export function useBatchCreateCollections() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      task_id: string;
      target_episodes: number;
      target_trials?: number;
      operator_ids: string[];
      priority?: number;
      due_date?: string;
    }) => apiClient.post<Collection[]>("/api/v1/collections/batch", body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
}

export function useArchiveCollection() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/collections/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collections"] });
      queryClient.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
}

export function useRestoreCollection() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.post(`/api/v1/collections/${id}/restore`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collections"] });
      queryClient.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
}

export function useDeleteCollection() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) =>
      apiClient.del(`/api/v1/collections/${id}/permanent`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["collections"] });
      queryClient.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
}

// ---- Episodes ----

export function useEpisodes(collectionId: string | null) {
  return useQuery<Episode[]>({
    queryKey: ["episodes", { collection_id: collectionId }],
    queryFn: () =>
      apiClient.get<Episode[]>(
        `/api/v1/episodes?collection_id=${collectionId}`,
      ),
    enabled: !!collectionId,
  });
}

export function useDiscardEpisode() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (episodeId: string) =>
      apiClient.patch<Episode>(`/api/v1/episodes/${episodeId}`, {
        status: "discarded",
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["episodes"] });
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
}

// ---- Tasks (stub -- may be superseded by dedicated api/tasks.ts) ----

export function useTasks() {
  return useQuery<Task[]>({
    queryKey: ["tasks"],
    queryFn: () => apiClient.get<Task[]>("/api/v1/tasks"),
  });
}

// ---- Users (stub -- may be superseded by dedicated api/users.ts) ----

export function useUsers() {
  return useQuery<User[]>({
    queryKey: ["users"],
    queryFn: () => apiClient.get<User[]>("/api/v1/users"),
  });
}

// ---- Stations (stub -- may be superseded by dedicated api/stations.ts) ----

export function useStations() {
  return useQuery<Station[]>({
    queryKey: ["stations"],
    queryFn: () => apiClient.get<Station[]>("/api/v1/stations"),
  });
}
