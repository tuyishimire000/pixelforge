// TanStack Query hooks for station fleet operations.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Station, StationEvent, StationApprovalStatus, StationType } from "@/lib/types";

// ---- Query keys ----

const stationKeys = {
  all: ["stations"] as const,
  detail: (id: string) => ["stations", id] as const,
  events: (id: string) => ["stations", id, "events"] as const,
};

// ---- Hooks ----

export function useStations() {
  return useQuery<Station[]>({
    queryKey: stationKeys.all,
    queryFn: () => apiClient.get<Station[]>("/api/v1/stations"),
    refetchInterval: 60_000, // WebSocket handles real-time; poll is a fallback
    staleTime: 30_000,
  });
}

export function useStation(id: string | null) {
  return useQuery<Station>({
    queryKey: stationKeys.detail(id!),
    queryFn: () => apiClient.get<Station>(`/api/v1/stations/${id}`),
    enabled: !!id,
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

export function useStationEvents(id: string | null, params?: { limit?: number }) {
  const limit = params?.limit ?? 50;
  return useQuery<StationEvent[]>({
    queryKey: [...stationKeys.events(id!), limit],
    queryFn: () =>
      apiClient.get<StationEvent[]>(
        `/api/v1/stations/${id}/events?limit=${limit}`
      ),
    enabled: !!id,
  });
}

export function useUpdateStation() {
  const queryClient = useQueryClient();
  return useMutation<
    Station,
    Error,
    { id: string; data: Record<string, unknown> }
  >({
    mutationFn: ({ id, data }) =>
      apiClient.patch<Station>(`/api/v1/stations/${id}`, data),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: stationKeys.all });
      queryClient.invalidateQueries({ queryKey: stationKeys.detail(variables.id) });
      // Refresh facility station counts if facility_id changed
      if ("facility_id" in variables.data) {
        queryClient.invalidateQueries({ queryKey: ["facilities"] });
      }
    },
  });
}

export function useCreateStation() {
  const queryClient = useQueryClient();
  return useMutation<
    Station,
    Error,
    { name: string; station_type: StationType; description?: string }
  >({
    mutationFn: (data) =>
      apiClient.post<Station>("/api/v1/stations", data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: stationKeys.all });
    },
  });
}

export function useArchiveStation() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/stations/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: stationKeys.all });
    },
  });
}

export function useRestoreStation() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) =>
      apiClient.post<void>(`/api/v1/stations/${id}/restore`, {}),
    onSuccess: (_data, id) => {
      queryClient.invalidateQueries({ queryKey: stationKeys.all });
      queryClient.invalidateQueries({ queryKey: stationKeys.detail(id) });
    },
  });
}

export function useApproveStation() {
  const queryClient = useQueryClient();
  return useMutation<
    Station,
    Error,
    { id: string; approval_status: StationApprovalStatus }
  >({
    mutationFn: ({ id, approval_status }) =>
      apiClient.patch<Station>(`/api/v1/stations/${id}/approve`, {
        approval_status,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: stationKeys.all });
    },
  });
}
