// Debounced local auto-save hook.
//
// Subscribes to the Zustand timeline store's isDirty flag. When dirty,
// waits 1 second (debounced), then POSTs segments to the local server
// which writes 10_segments_edited.json.

import { useEffect, useRef, useState } from "react";
import { useTimelineStore, type TimelineState } from "@/stores/timeline-store";
import type { SaveStatus } from "@/lib/types";

const DEBOUNCE_MS = 1000;

function segmentsToPipelineFormat(
  segments: TimelineState["segments"],
): unknown[] {
  return segments.map((s) => ({
    id: s.id,
    start_frame: s.start_frame,
    end_frame: s.end_frame,
    label: s.label,
    label_text: s.label_text,
    narration: s.narration,
    confidence: s.confidence,
    confidence_breakdown: s.confidence_breakdown,
    source: s.source,
    group: s.group,
    boundary_tier_start: s.boundary_tier_start,
    boundary_tier_end: s.boundary_tier_end,
    needs_review: s.needs_review,
    arm_actions: s.arm_actions,
    arm_disagreement: s.arm_disagreement,
  }));
}

async function doSave(
  episodeId: string,
  setStatus: (s: SaveStatus) => void,
  isSavingRef: React.RefObject<boolean>,
) {
  const store = useTimelineStore.getState();
  if (!store.isDirty || isSavingRef.current) return;

  isSavingRef.current = true;
  setStatus("saving");

  try {
    const payload = segmentsToPipelineFormat(store.segments);
    const res = await fetch(`/api/episodes/${encodeURIComponent(episodeId)}/save`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      throw new Error(`Save failed: ${res.status} ${res.statusText}`);
    }

    useTimelineStore.getState().markSaved(store.annotationVersion + 1);
    setStatus("saved");
  } catch (err) {
    console.error("Auto-save error:", err);
    setStatus("error");
  } finally {
    isSavingRef.current = false;
  }
}

export function useLocalSave(episodeId: string | null): SaveStatus {
  const [status, setStatus] = useState<SaveStatus>("idle");
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isSavingRef = useRef(false);

  useEffect(() => {
    if (!episodeId) return;

    const unsub = useTimelineStore.subscribe(
      (state: TimelineState, prevState: TimelineState) => {
        if (!state.isDirty) return;
        if (
          state.isDirty === prevState.isDirty &&
          state.segments === prevState.segments
        )
          return;

        if (timerRef.current) {
          clearTimeout(timerRef.current);
        }

        timerRef.current = setTimeout(() => {
          doSave(episodeId, setStatus, isSavingRef);
        }, DEBOUNCE_MS);
      },
    );

    return () => {
      unsub();
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [episodeId]);

  return status;
}
