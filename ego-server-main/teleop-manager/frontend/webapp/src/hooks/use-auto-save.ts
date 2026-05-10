// Debounced auto-save hook with optimistic locking.
//
// Subscribes to the Zustand timeline store's isDirty flag. When dirty,
// waits 1 second (debounced), then saves segments via PUT annotation
// version with optimistic locking. Returns current save status.

import { useEffect, useRef, useCallback, useState } from "react";
import { toast } from "sonner";
import { apiClient, ApiError } from "@/lib/api-client";
import { useTimelineStore, type TimelineState } from "@/stores/timeline-store";
import type { Annotation, AnnotationSegment, VocabularyLabel } from "@/lib/types";

export type SaveStatus = "saved" | "saving" | "error" | "idle";

const DEBOUNCE_MS = 1000;

/**
 * Converts EditorSegment[] back to the API's AnnotationSegment[] format
 * for the PUT endpoint payload.
 */
function segmentsToApiFormat(
  segments: TimelineState["segments"],
  vocabularyLabels: VocabularyLabel[] | null,
): AnnotationSegment[] {
  const byId = new Map((vocabularyLabels ?? []).map((l) => [l.id, l]));
  const byName = new Map((vocabularyLabels ?? []).map((l) => [l.name, l]));

  return segments.map((s) => {
    const vocab =
      byId.get(s.label) ||
      byName.get(s.label) ||
      byName.get(s.label_text);

    const labelId = vocab?.id ?? s.label;
    const labelText = vocab?.name ?? s.label_text ?? s.label;

    return {
      id: s.id,
      start_frame: s.start_frame,
      end_frame: s.end_frame,
      label: labelId,
      label_text: labelText,
      narration: s.narration,
      confidence: s.confidence,
      confidence_breakdown: s.confidence_breakdown as AnnotationSegment["confidence_breakdown"],
      source: s.source,
      group: s.group,
      boundary_tier_start: s.boundary_tier_start as AnnotationSegment["boundary_tier_start"],
      boundary_tier_end: s.boundary_tier_end as AnnotationSegment["boundary_tier_end"],
      needs_review: s.needs_review,
      arm_actions: s.arm_actions,
      arm_disagreement: s.arm_disagreement,
    };
  });
}

/**
 * Shared save logic: PUT annotation version with optimistic locking.
 * Used by both debounced auto-save and flush-on-submit.
 *
 * @returns The saved Annotation (with new version number)
 * @throws ApiError on 409 conflict or other HTTP errors
 */
async function saveAnnotationVersion(
  episodeId: string,
  vocabularyLabels: VocabularyLabel[] | null,
): Promise<Annotation> {
  const store = useTimelineStore.getState();
  return apiClient.put<Annotation>(
    `/api/v1/annotations/episode/${episodeId}`,
    {
      segments: segmentsToApiFormat(store.segments, vocabularyLabels),
      expected_version: store.annotationVersion,
    },
  );
}

async function doSave(
  episodeId: string,
  vocabularyLabels: VocabularyLabel[] | null,
  setStatus: (s: SaveStatus) => void,
  isSavingRef: React.RefObject<boolean>,
) {
  const store = useTimelineStore.getState();
  if (!store.isDirty || isSavingRef.current) return;

  isSavingRef.current = true;
  setStatus("saving");

  try {
    const result = await saveAnnotationVersion(episodeId, vocabularyLabels);
    useTimelineStore.getState().markSaved(result.version);
    setStatus("saved");
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) {
      toast.error(
        "Version conflict -- another session modified this annotation. Please refresh.",
      );
    } else {
      const message = err instanceof Error ? err.message : "Unknown error";
      toast.error(`Failed to save: ${message}`);
    }
    setStatus("error");
  } finally {
    isSavingRef.current = false;
  }
}

export function useAutoSave(
  episodeId: string | null,
  vocabularyLabels: VocabularyLabel[] | null,
): SaveStatus {
  const [status, setStatus] = useState<SaveStatus>("idle");
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isSavingRef = useRef(false);

  // Subscribe to store changes and debounce saves
  useEffect(() => {
    if (!episodeId) return;

    const unsub = useTimelineStore.subscribe(
      (state: TimelineState, prevState: TimelineState) => {
        // Only react when isDirty changes to true, or segments change while dirty
        if (!state.isDirty) return;
        if (state.isDirty === prevState.isDirty && state.segments === prevState.segments) return;

        // Clear existing debounce timer
        if (timerRef.current) {
          clearTimeout(timerRef.current);
        }

        timerRef.current = setTimeout(() => {
          doSave(episodeId, vocabularyLabels, setStatus, isSavingRef);
        }, DEBOUNCE_MS);
      },
    );

    return () => {
      unsub();
      // Clear timer on unmount
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [episodeId, vocabularyLabels]);

  return status;
}

/**
 * Returns a function that flushes any pending auto-save.
 * Used by the submit flow to ensure everything is saved before transition.
 */
export function useFlushAutoSave(
  episodeId: string | null,
  vocabularyLabels: VocabularyLabel[] | null,
) {
  return useCallback(async () => {
    const store = useTimelineStore.getState();
    if (!store.isDirty || !episodeId) return;

    const result = await saveAnnotationVersion(episodeId, vocabularyLabels);
    useTimelineStore.getState().markSaved(result.version);
  }, [episodeId, vocabularyLabels]);
}
