// TanStack Query hooks for saved robot config CRUD.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { RobotConfig } from "@/lib/robot-config";

export interface SavedRobotConfig {
  id: string;
  name: string;
  description: string | null;
  config: RobotConfig;
  created_by: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string | null;
}

export interface SavedRobotConfigCreate {
  name: string;
  description?: string | null;
  config: RobotConfig;
}

const keys = {
  all: ["saved-robot-configs"] as const,
};

export function useSavedRobotConfigs() {
  return useQuery<SavedRobotConfig[]>({
    queryKey: keys.all,
    queryFn: () => apiClient.get<SavedRobotConfig[]>("/api/v1/robot-configs"),
    staleTime: 5 * 60 * 1000,
  });
}

export function useCreateSavedRobotConfig() {
  const queryClient = useQueryClient();
  return useMutation<SavedRobotConfig, Error, SavedRobotConfigCreate>({
    mutationFn: (payload) =>
      apiClient.post<SavedRobotConfig>("/api/v1/robot-configs", payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.all });
    },
  });
}

export interface SavedRobotConfigUpdatePayload {
  name?: string;
  description?: string | null;
  config?: RobotConfig;
}

export function useUpdateSavedRobotConfig() {
  const queryClient = useQueryClient();
  return useMutation<SavedRobotConfig, Error, { id: string; payload: SavedRobotConfigUpdatePayload }>({
    mutationFn: ({ id, payload }) =>
      apiClient.patch<SavedRobotConfig>(`/api/v1/robot-configs/${id}`, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.all });
    },
  });
}

export function useDeleteSavedRobotConfig() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/robot-configs/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.all });
    },
  });
}
