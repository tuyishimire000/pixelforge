// TanStack Query hooks for invitation management.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Invitation, UserRole } from "@/lib/types";

// ---- Query keys ----

const invitationKeys = {
  all: ["invitations"] as const,
  list: () => ["invitations"] as const,
  validate: (token: string) => ["invitations", token, "validate"] as const,
};

// ---- Types ----

export interface InviteRequest {
  email: string;
  role: UserRole;
}

export interface BulkInviteRequest {
  emails: string[];
  role: UserRole;
}

export interface AcceptInviteRequest {
  token: string;
  display_name: string;
  password: string;
}

export interface ValidateInviteResponse {
  email: string;
  role: string;
  expires_at: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

// ---- API functions ----

async function fetchInvitations(): Promise<Invitation[]> {
  return apiClient.get<Invitation[]>("/api/v1/invitations");
}

async function createInvitation(data: InviteRequest): Promise<Invitation> {
  return apiClient.post<Invitation>("/api/v1/invitations", data);
}

async function bulkInvite(data: BulkInviteRequest): Promise<Invitation[]> {
  return apiClient.post<Invitation[]>("/api/v1/invitations/bulk", data);
}

async function resendInvitation(id: string): Promise<Invitation> {
  return apiClient.post<Invitation>(`/api/v1/invitations/${id}/resend`);
}

async function deleteInvitation(id: string): Promise<void> {
  return apiClient.delete(`/api/v1/invitations/${id}`);
}

async function validateInvite(token: string): Promise<ValidateInviteResponse> {
  return apiClient.get<ValidateInviteResponse>(`/api/v1/invitations/${token}/validate`);
}

async function acceptInvite(data: AcceptInviteRequest): Promise<TokenResponse> {
  return apiClient.post<TokenResponse>("/api/v1/auth/accept-invite", data);
}

// ---- Hooks ----

export function useInvitations() {
  return useQuery({
    queryKey: invitationKeys.list(),
    queryFn: fetchInvitations,
  });
}

export function useCreateInvitation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: createInvitation,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: invitationKeys.all });
    },
  });
}

export function useBulkInvite() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: bulkInvite,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: invitationKeys.all });
    },
  });
}

export function useResendInvitation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: resendInvitation,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: invitationKeys.all });
    },
  });
}

export function useDeleteInvitation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: deleteInvitation,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: invitationKeys.all });
    },
  });
}

export function useValidateInvite(token: string) {
  return useQuery({
    queryKey: invitationKeys.validate(token),
    queryFn: () => validateInvite(token),
    enabled: !!token,
    retry: false,
  });
}

export function useAcceptInvite() {
  return useMutation({
    mutationFn: acceptInvite,
  });
}