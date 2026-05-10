// TanStack Query hooks for annotation CRUD operations.

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { Annotation, AnnotationSegment } from "@/lib/types";

// ---- Query key factory ----

export const annotationKeys = {
  all: ["annotations"] as const,
  forEpisode: (episodeId: string) =>
    ["annotations", "episode", episodeId] as const,
  latest: (episodeId: string) =>
    ["annotations", "episode", episodeId, "latest"] as const,
  detail: (annotationId: string) =>
    ["annotations", annotationId] as const,
};

// ---- Queries ----

/** Fetch the latest annotation version for an episode. */
export function useLatestAnnotation(episodeId: string | null) {
  return useQuery<Annotation>({
    queryKey: annotationKeys.latest(episodeId!),
    queryFn: () =>
      apiClient.get<Annotation>(
        `/api/v1/annotations/episode/${episodeId}/latest`,
      ),
    enabled: !!episodeId,
  });
}

/** Fetch all annotation versions for an episode, ordered by version DESC. */
export function useAnnotationVersions(episodeId: string | null) {
  return useQuery<Annotation[]>({
    queryKey: annotationKeys.forEpisode(episodeId!),
    queryFn: () =>
      apiClient.get<Annotation[]>(
        `/api/v1/annotations/episode/${episodeId}`,
      ),
    enabled: !!episodeId,
  });
}

// ---- Mutations ----

interface CreateVersionPayload {
  episodeId: string;
  segments: AnnotationSegment[];
  expected_version: number;
  status?: string;
  metadata?: Record<string, unknown>;
}

/** Create a new annotation version (immutable update with optimistic locking). */
export function useCreateAnnotationVersion() {
  const queryClient = useQueryClient();
  return useMutation<Annotation, Error, CreateVersionPayload>({
    mutationFn: ({ episodeId, ...body }) =>
      apiClient.put<Annotation>(
        `/api/v1/annotations/episode/${episodeId}`,
        body,
      ),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({
        queryKey: annotationKeys.forEpisode(variables.episodeId),
      });
      queryClient.invalidateQueries({
        queryKey: annotationKeys.latest(variables.episodeId),
      });
    },
  });
}

interface UpdateStatusPayload {
  annotationId: string;
  status: string;
}

/** Update annotation status only (state machine enforced). */
export function useUpdateAnnotationStatus() {
  const queryClient = useQueryClient();
  return useMutation<Annotation, Error, UpdateStatusPayload>({
    mutationFn: ({ annotationId, status }) =>
      apiClient.patch<Annotation>(
        `/api/v1/annotations/${annotationId}/status`,
        { status },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: annotationKeys.all });
    },
  });
}

// ---- Regenerate narration ----

interface RegeneratePayload {
  annotationId: string;
  segmentId: string;
}

interface RegenerateResponse {
  narration: string;
  source: string;
}

/** Regenerate narration for a single segment via VLM. */
export function useRegenerateNarration() {
  return useMutation<RegenerateResponse, Error, RegeneratePayload>({
    mutationFn: ({ annotationId, segmentId }) =>
      apiClient.post<RegenerateResponse>(
        `/api/v1/annotations/${annotationId}/segments/${segmentId}/regenerate`,
      ),
  });
}
