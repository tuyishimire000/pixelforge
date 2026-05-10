// TanStack Query hooks for authentication and password reset.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { User } from "@/lib/types";

// ---- Types ----

export interface ForgotPasswordRequest {
  email: string;
}

export interface ResetPasswordRequest {
  token: string;
  password: string;
}

export interface UpdateProfileRequest {
  display_name?: string;
  email?: string;
  password?: string;
  current_password?: string;
}

export interface SessionInfo {
  id: string;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  last_used_at: string;
  is_current: boolean;
}

// ---- API functions ----

async function forgotPassword(data: ForgotPasswordRequest): Promise<{ message: string }> {
  return apiClient.post<{ message: string }>("/api/v1/auth/forgot-password", data);
}

async function resetPassword(data: ResetPasswordRequest): Promise<{ message: string }> {
  return apiClient.post<{ message: string }>("/api/v1/auth/reset-password", data);
}

async function updateProfile(data: UpdateProfileRequest): Promise<User> {
  return apiClient.patch<User>("/api/v1/auth/me", data);
}

async function getCurrentUser(): Promise<User> {
  return apiClient.get<User>("/api/v1/auth/me");
}

async function fetchSessions(): Promise<SessionInfo[]> {
  return apiClient.get<SessionInfo[]>("/api/v1/auth/sessions");
}

async function revokeSession(sessionId: string): Promise<void> {
  return apiClient.del(`/api/v1/auth/sessions/${sessionId}`);
}

async function revokeAllSessions(): Promise<{ revoked: number }> {
  return apiClient.delete<{ revoked: number }>("/api/v1/auth/sessions");
}

async function logoutServer(): Promise<void> {
  return apiClient.post<void>("/api/v1/auth/logout");
}

// ---- Hooks ----

export function useForgotPassword() {
  return useMutation({
    mutationFn: forgotPassword,
  });
}

export function useResetPassword() {
  return useMutation({
    mutationFn: resetPassword,
  });
}

export function useUpdateProfile() {
  return useMutation({
    mutationFn: updateProfile,
  });
}

export function useCurrentUser() {
  return useQuery({
    queryKey: ["auth", "me"],
    queryFn: getCurrentUser,
  });
}

export function useSessions() {
  return useQuery({
    queryKey: ["auth", "sessions"],
    queryFn: fetchSessions,
  });
}

export function useRevokeSession() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: revokeSession,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["auth", "sessions"] });
    },
  });
}

export function useRevokeAllSessions() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: revokeAllSessions,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["auth", "sessions"] });
    },
  });
}

export function useLogout() {
  return useMutation({
    mutationFn: logoutServer,
  });
}