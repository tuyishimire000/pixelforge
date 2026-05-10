// TanStack Query hooks for camera module lookup and admin CRUD.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";

export interface CameraModule {
  id: string;
  slug: string;
  name: string;
  manufacturer: string;
  camera_type: string;
  default_width: number;
  default_height: number;
  default_fps: number;
  default_jpeg_quality: number;
  max_width: number | null;
  max_height: number | null;
  max_fps: number | null;
  description: string | null;
  is_active: boolean;
  created_at: string;
}

export interface CameraModuleCreate {
  slug: string;
  name: string;
  manufacturer: string;
  camera_type: string;
  default_width: number;
  default_height: number;
  default_fps: number;
  default_jpeg_quality?: number;
  max_width?: number | null;
  max_height?: number | null;
  max_fps?: number | null;
  description?: string | null;
}

export type CameraModuleUpdate = Partial<Omit<CameraModuleCreate, "slug">> & { is_active?: boolean };

const cameraModuleKeys = {
  all: ["camera-modules"] as const,
};

export function useCameraModules() {
  return useQuery<CameraModule[]>({
    queryKey: cameraModuleKeys.all,
    queryFn: () => apiClient.get<CameraModule[]>("/api/v1/camera-modules"),
    staleTime: 5 * 60 * 1000, // 5 minutes
  });
}

export function useCreateCameraModule() {
  const queryClient = useQueryClient();
  return useMutation<CameraModule, Error, CameraModuleCreate>({
    mutationFn: (data) => apiClient.post<CameraModule>("/api/v1/camera-modules", data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: cameraModuleKeys.all });
    },
  });
}

export function useUpdateCameraModule() {
  const queryClient = useQueryClient();
  return useMutation<CameraModule, Error, { id: string; data: CameraModuleUpdate }>({
    mutationFn: ({ id, data }) => apiClient.patch<CameraModule>(`/api/v1/camera-modules/${id}`, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: cameraModuleKeys.all });
    },
  });
}

export function useDeleteCameraModule() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.delete(`/api/v1/camera-modules/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: cameraModuleKeys.all });
    },
  });
}
