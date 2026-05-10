import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type {
  ApplyTemplateResponse,
  ConflictDetail,
  ScheduleConfig,
  ShiftTemplate,
  ShiftAssignment,
  ShiftCollectionLink,
  ShiftDetail,
  ShiftPlan,
  ShiftPlanOperator,
  WeekSchedule,
  ShiftType,
  ProductivityAnalytics,
} from "@/lib/types";

const scheduleKeys = {
  config: ["schedules", "config"] as const,
  templates: ["schedules", "templates"] as const,
  template: (id: string) => ["schedules", "templates", id] as const,
  week: (start: string, category: string) => ["schedules", "week", start, category] as const,
  shiftDetail: (date: string, shiftType: string) =>
    ["schedules", "shift", date, shiftType] as const,
  productivity: (start: string, end: string, category: string) =>
    ["schedules", "productivity", start, end, category] as const,
};

// ---- Config ----

export function useScheduleConfig() {
  return useQuery<ScheduleConfig>({
    queryKey: scheduleKeys.config,
    queryFn: () => apiClient.get<ScheduleConfig>("/api/v1/schedules/config"),
    staleTime: 5 * 60 * 1000, // timezone rarely changes
  });
}

// ---- Templates ----

export function useShiftTemplates() {
  return useQuery<ShiftTemplate[]>({
    queryKey: scheduleKeys.templates,
    queryFn: () => apiClient.get<ShiftTemplate[]>("/api/v1/schedules/templates"),
  });
}

export function useShiftTemplate(id: string | null) {
  return useQuery<ShiftTemplate>({
    queryKey: scheduleKeys.template(id!),
    queryFn: () => apiClient.get<ShiftTemplate>(`/api/v1/schedules/templates/${id}`),
    enabled: !!id,
  });
}

export function useCreateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      name: string;
      is_active?: boolean;
      entries?: { day_of_week: number; shift_type: ShiftType; operator_id: string }[];
    }) => apiClient.post<ShiftTemplate>("/api/v1/schedules/templates", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: scheduleKeys.templates });
    },
  });
}

export function useUpdateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: string;
      name?: string;
      is_active?: boolean;
      entries?: { day_of_week: number; shift_type: ShiftType; operator_id: string }[];
    }) => apiClient.patch<ShiftTemplate>(`/api/v1/schedules/templates/${id}`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: scheduleKeys.templates });
    },
  });
}

export function useDeleteTemplate() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/schedules/templates/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: scheduleKeys.templates });
    },
  });
}

// ---- Week Schedule ----

export function useWeekSchedule(weekStart: string, category: string = "teleop") {
  return useQuery<WeekSchedule>({
    queryKey: scheduleKeys.week(weekStart, category),
    queryFn: () => apiClient.get<WeekSchedule>(`/api/v1/schedules/week?start=${weekStart}&category=${category}`),
  });
}

export function useApplyTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { template_id: string; week_start: string }) =>
      apiClient.post<ApplyTemplateResponse>("/api/v1/schedules/apply-template", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
    },
  });
}

export function useCreateAssignment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      date: string;
      shift_type: ShiftType;
      operator_id: string;
      category?: string;
      notes?: string;
    }) => apiClient.post<ShiftAssignment>("/api/v1/schedules/assignments", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
    },
  });
}

export function useDeleteAssignment() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/schedules/assignments/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
    },
  });
}

export function useSetAssignmentCollections() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      assignmentId,
      collectionIds,
    }: {
      assignmentId: string;
      collectionIds: string[];
    }) =>
      apiClient.put<ShiftCollectionLink[]>(
        `/api/v1/schedules/assignments/${assignmentId}/collections`,
        { collection_ids: collectionIds },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
    },
  });
}

// ---- Shift Detail & Plans ----

export function useShiftDetail(date: string, shiftType: string, category: string = "teleop") {
  return useQuery<ShiftDetail>({
    queryKey: scheduleKeys.shiftDetail(date, shiftType),
    queryFn: () =>
      apiClient.get<ShiftDetail>(`/api/v1/schedules/shift/${date}/${shiftType}?category=${category}`),
  });
}

export function useCreateShiftPlan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      date: string;
      shift_type: ShiftType;
      collection_id: string;
      target_episodes?: number;
      notes?: string;
    }) => apiClient.post<ShiftPlan>("/api/v1/schedules/shift-plans", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "shift"] });
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
    },
  });
}

export function useUpdateShiftPlan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: string;
      target_episodes?: number;
      notes?: string;
    }) => apiClient.patch<ShiftPlan>(`/api/v1/schedules/shift-plans/${id}`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "shift"] });
    },
  });
}

export function useDeleteShiftPlan() {
  const qc = useQueryClient();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiClient.del(`/api/v1/schedules/shift-plans/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "shift"] });
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
    },
  });
}

export function useSetShiftOperators() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      date,
      shiftType,
      operatorIds,
    }: {
      date: string;
      shiftType: string;
      operatorIds: string[];
    }) =>
      apiClient.put<ShiftAssignment[]>(
        `/api/v1/schedules/shift/${date}/${shiftType}/operators`,
        { operator_ids: operatorIds },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "shift"] });
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
    },
  });
}

export function useBulkCreateAssignments() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      assignments: {
        date: string;
        shift_type: ShiftType;
        operator_id: string;
        category?: string;
        notes?: string;
      }[];
    }) =>
      apiClient.post<{ created: ShiftAssignment[]; skipped: number; conflicts: ConflictDetail[] }>(
        "/api/v1/schedules/assignments/bulk",
        body,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "week"] });
      qc.invalidateQueries({ queryKey: ["schedules", "shift"] });
    },
  });
}

export function useSetPlanOperators() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      planId,
      operatorIds,
    }: {
      planId: string;
      operatorIds: string[];
    }) =>
      apiClient.put<ShiftPlanOperator[]>(
        `/api/v1/schedules/shift-plans/${planId}/operators`,
        { operator_ids: operatorIds },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules", "shift"] });
    },
  });
}

// ---- Productivity Analytics ----

export function useProductivityAnalytics(
  startDate: string,
  endDate: string,
  category: string = "teleop",
  enabled: boolean = true,
) {
  return useQuery<ProductivityAnalytics>({
    queryKey: scheduleKeys.productivity(startDate, endDate, category),
    queryFn: () =>
      apiClient.get<ProductivityAnalytics>(
        `/api/v1/schedules/productivity?start_date=${startDate}&end_date=${endDate}&category=${category}`,
      ),
    staleTime: 60_000,
    enabled,
  });
}
