// TanStack Query hooks for dashboard overview and activity feed.

import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { DashboardOverview, ActivityEvent, AdminSummary } from "@/lib/types";

export function useOverview() {
  return useQuery<DashboardOverview>({
    queryKey: ["dashboard-overview"],
    queryFn: () => apiClient.get<DashboardOverview>("/api/v1/dashboard/overview"),
    refetchInterval: 30_000,
  });
}

export function useAdminSummary() {
  return useQuery<AdminSummary>({
    queryKey: ["dashboard-admin-summary"],
    queryFn: () => apiClient.get<AdminSummary>("/api/v1/dashboard/admin-summary"),
    refetchInterval: 30_000,
  });
}

export function useActivity(limit: number = 50) {
  return useQuery<ActivityEvent[]>({
    queryKey: ["dashboard-activity", limit],
    queryFn: () =>
      apiClient.get<ActivityEvent[]>(`/api/v1/dashboard/activity?limit=${limit}`),
    refetchInterval: 60_000,
  });
}
