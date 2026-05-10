// TanStack Query hooks for user management and approval workflow.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type {
  User,
  UserRole,
  UserApprovalStatus,
  Collection,
} from "@/lib/types";

// ---- Query keys ----

const userKeys = {
  all: ["users"] as const,
  list: (filters: UserFilters) => ["users", filters] as const,
  detail: (id: string) => ["users", id] as const,
};

// ---- Types ----

export interface UserFilters {
  role?: UserRole;
  approval_status?: UserApprovalStatus;
}

export interface UserCreatePayload {
  display_name: string;
  email: string;
  password: string;
  role: UserRole;
}

export interface UserUpdatePayload {
  display_name?: string;
  email?: string;
  role?: UserRole;
  is_active?: boolean;
  approval_status?: UserApprovalStatus;
}

// ---- Hooks ----

export function useUsers(filters?: UserFilters) {
  const params = new URLSearchParams();
  if (filters?.role) params.set("role", filters.role);
  if (filters?.approval_status)
    params.set("approval_status", filters.approval_status);
  const qs = params.toString();
  const path = qs ? `/api/v1/users?${qs}` : "/api/v1/users";

  return useQuery<User[]>({
    queryKey: filters ? userKeys.list(filters) : userKeys.all,
    queryFn: () => apiClient.get<User[]>(path),
  });
}

export function useUser(id: string | null) {
  return useQuery<User>({
    queryKey: userKeys.detail(id!),
    queryFn: () => apiClient.get<User>(`/api/v1/users/${id}`),
    enabled: !!id,
  });
}

export function useCreateUser() {
  const queryClient = useQueryClient();
  return useMutation<User, Error, UserCreatePayload>({
    mutationFn: (payload) => apiClient.post<User>("/api/v1/users", payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: userKeys.all });
    },
  });
}

export function useUpdateUser() {
  const queryClient = useQueryClient();
  return useMutation<User, Error, { id: string; payload: UserUpdatePayload }>({
    mutationFn: ({ id, payload }) =>
      apiClient.patch<User>(`/api/v1/users/${id}`, payload),
    onSuccess: (_data, { id }) => {
      queryClient.invalidateQueries({ queryKey: userKeys.all });
      queryClient.invalidateQueries({ queryKey: userKeys.detail(id) });
    },
  });
}

// ---- Activity hooks ----

/** Fetch collections assigned to a specific operator. */
export function useUserCollections(userId: string | null) {
  return useQuery<Collection[]>({
    queryKey: ["users", userId, "collections"],
    queryFn: async () => {
      const all = await apiClient.get<Collection[]>("/api/v1/collections");
      return all.filter((c) => c.assigned_operator_id === userId);
    },
    enabled: !!userId,
  });
}
