// TanStack Query hooks for facility CRUD.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Facility } from "@/lib/types";

// ---- Query keys ----

const facilityKeys = {
  all: ["facilities"] as const,
  detail: (id: string) => ["facilities", id] as const,
};

// ---- Types ----

export interface FacilityCreatePayload {
  name: string;
  raw?: string;
  tailscale_ip?: string | null;
  minio_internal_endpoint?: string;
  minio_external_endpoint?: string;
  minio_access_key?: string;
  minio_secret_key?: string;
  minio_bucket?: string;
  minio_region?: string;
}

export type FacilityUpdatePayload = Partial<FacilityCreatePayload>;

// ---- Hooks ----

export function useFacilities() {
  return useQuery<Facility[]>({
    queryKey: facilityKeys.all,
    queryFn: () => apiClient.get<Facility[]>("/api/v1/facilities"),
  });
}

export function useFacility(id: string | null) {
  return useQuery<Facility>({
    queryKey: facilityKeys.detail(id!),
    queryFn: () => apiClient.get<Facility>(`/api/v1/facilities/${id}`),
    enabled: !!id,
  });
}

export function useCreateFacility() {
  const queryClient = useQueryClient();
  return useMutation<Facility, Error, FacilityCreatePayload>({
    mutationFn: (data) =>
      apiClient.post<Facility>("/api/v1/facilities", data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: facilityKeys.all });
    },
  });
}

export function useUpdateFacility() {
  const queryClient = useQueryClient();
  return useMutation<Facility, Error, { id: string; data: FacilityUpdatePayload }>({
    mutationFn: ({ id, data }) =>
      apiClient.patch<Facility>(`/api/v1/facilities/${id}`, data),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: facilityKeys.all });
      queryClient.invalidateQueries({ queryKey: facilityKeys.detail(variables.id) });
    },
  });
}

export function useDeleteFacility() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/facilities/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: facilityKeys.all });
    },
  });
}
