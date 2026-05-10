// Zustand store for the timeline segment editor with Zundo undo/redo.

import { create } from "zustand";
import { temporal } from "zundo";
import { immer } from "zustand/middleware/immer";
import { throttle } from "lodash-es";

// ---- Helpers ----

/** Generate a UUID, with fallback for environments without crypto.randomUUID. */
function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  // Fallback: pseudo-random UUID v4
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

// ---- Types ----

export interface EditorSegment {
  id: string;
  start_frame: number;
  end_frame: number;
  label: string;
  label_text: string;
  narration: string | null;
  confidence: number | null;
  confidence_breakdown?: {
    version?: number;
    method?: string;
    score?: number;
    weights?: {
      boundary?: number;
      agreement?: number;
      stability?: number;
    };
    components?: {
      boundary?: number;
      agreement?: number;
      stability?: number;
    };
    penalties?: {
      boundary_tier?: number;
      total?: number;
    };
    details?: {
      agreement_std?: number;
      boundary_tier_start?: string | null;
      boundary_tier_end?: string | null;
    };
  } | null;
  source: string; // "ai_ensemble" | "manual" | "ai_regenerated"
  needs_review: boolean;
  boundary_tier_start: string | null;
  boundary_tier_end: string | null;
  group: string | null;
  arm_actions?: Record<string, { label: string }>;
  arm_disagreement?: boolean;
}

export type ZoomPreset = "fit" | "10s" | "30s" | "1min";

export interface TimelineState {
  // Data
  segments: EditorSegment[];
  episodeId: string | null;
  annotationVersion: number;
  totalFrames: number;
  fps: number;

  // UI state
  selectedSegmentId: string | null;
  playheadFrame: number;
  zoomPreset: ZoomPreset;
  scrollOffset: number;
  isDirty: boolean;
  isPlaying: boolean;

  // Actions
  initEditor: (
    episodeId: string,
    segments: EditorSegment[],
    totalFrames: number,
    fps: number,
    version: number,
  ) => void;
  setSegments: (segments: EditorSegment[]) => void;
  selectSegment: (id: string | null) => void;
  setPlayheadFrame: (frame: number) => void;
  setIsPlaying: (playing: boolean) => void;
  dragBoundary: (
    segmentId: string,
    edge: "start" | "end",
    newFrame: number,
  ) => void;
  splitAtPlayhead: () => void;
  mergeSelected: () => void;
  deleteSelected: () => void;
  changeLabel: (segmentId: string, label: string, labelText: string) => void;
  updateArmLabel: (
    segmentId: string,
    arm: string,
    armLabelText: string,
    canonicalLabel: string,
    canonicalLabelText: string,
  ) => void;
  updateNarration: (segmentId: string, narration: string) => void;
  setZoom: (preset: ZoomPreset) => void;
  setScrollOffset: (px: number) => void;
  markSaved: (newVersion: number) => void;
}

// ---- Store ----

export const useTimelineStore = create<TimelineState>()(
  temporal(
    immer((set) => ({
      // Data defaults
      segments: [],
      episodeId: null,
      annotationVersion: 0,
      totalFrames: 0,
      fps: 30,

      // UI defaults
      selectedSegmentId: null,
      playheadFrame: 0,
      zoomPreset: "fit" as ZoomPreset,
      scrollOffset: 0,
      isDirty: false,
      isPlaying: false,

      // ── Actions ──

      initEditor: (episodeId, segments, totalFrames, fps, version) =>
        set((state) => {
          state.episodeId = episodeId;
          state.segments = segments;
          state.totalFrames = totalFrames;
          state.fps = fps;
          state.annotationVersion = version;
          state.isDirty = false;
          state.selectedSegmentId = null;
          state.playheadFrame = 0;
        }),

      setSegments: (segments) =>
        set((state) => {
          state.segments = segments;
        }),

      selectSegment: (id) =>
        set((state) => {
          state.selectedSegmentId = id;
        }),

      setPlayheadFrame: (frame) =>
        set((state) => {
          state.playheadFrame = frame;
        }),

      setIsPlaying: (playing) =>
        set((state) => {
          state.isPlaying = playing;
        }),

      dragBoundary: (segmentId, edge, newFrame) =>
        set((state) => {
          const idx = state.segments.findIndex((s) => s.id === segmentId);
          if (idx === -1) return;
          const target = state.segments[idx]!;

          if (edge === "start") {
            target.start_frame = newFrame;
            if (idx > 0) {
              state.segments[idx - 1]!.end_frame = newFrame - 1;
            }
          } else {
            target.end_frame = newFrame;
            if (idx < state.segments.length - 1) {
              state.segments[idx + 1]!.start_frame = newFrame + 1;
            }
          }
          state.isDirty = true;
        }),

      splitAtPlayhead: () =>
        set((state) => {
          const frame = state.playheadFrame;
          const idx = state.segments.findIndex(
            (s) => s.start_frame <= frame && frame <= s.end_frame,
          );
          if (idx === -1) return;

          const seg = state.segments[idx]!;
          // Don't split if playhead is at the very start or end of the segment
          if (frame <= seg.start_frame || frame > seg.end_frame) return;

          const newId = generateId();
          const rightSegment: EditorSegment = {
            id: newId,
            start_frame: frame,
            end_frame: seg.end_frame,
            label: seg.label,
            label_text: seg.label_text,
            narration: seg.narration,
            confidence: seg.confidence,
            confidence_breakdown: seg.confidence_breakdown,
            source: "manual",
            needs_review: false,
            boundary_tier_start: null,
            boundary_tier_end: seg.boundary_tier_end,
            group: seg.group,
            arm_actions: seg.arm_actions,
            arm_disagreement: seg.arm_disagreement,
          };

          // Modify original segment to end before playhead
          seg.end_frame = frame - 1;
          seg.source = "manual";
          seg.boundary_tier_end = null;

          // Insert the new segment right after the original
          state.segments.splice(idx + 1, 0, rightSegment);
          state.selectedSegmentId = newId;
          state.isDirty = true;
        }),

      mergeSelected: () =>
        set((state) => {
          const idx = state.segments.findIndex(
            (s) => s.id === state.selectedSegmentId,
          );
          if (idx === -1 || idx >= state.segments.length - 1) return;

          const current = state.segments[idx]!;
          const next = state.segments[idx + 1]!;
          current.end_frame = next.end_frame;
          current.source = "manual";
          state.segments.splice(idx + 1, 1);
          state.isDirty = true;
        }),

      deleteSelected: () =>
        set((state) => {
          const idx = state.segments.findIndex(
            (s) => s.id === state.selectedSegmentId,
          );
          if (idx === -1) return;

          const deleted = state.segments[idx]!;

          // Absorb into previous segment, or next if deleting first
          if (idx > 0) {
            state.segments[idx - 1]!.end_frame = deleted.end_frame;
          } else if (state.segments.length > 1) {
            state.segments[idx + 1]!.start_frame = deleted.start_frame;
          }

          state.segments.splice(idx, 1);
          state.selectedSegmentId = null;
          state.isDirty = true;
        }),

      changeLabel: (segmentId, label, labelText) =>
        set((state) => {
          const seg = state.segments.find((s) => s.id === segmentId);
          if (!seg) return;
          seg.label = label;
          seg.label_text = labelText;
          seg.source = "manual";
          state.isDirty = true;
        }),

      updateArmLabel: (
        segmentId,
        arm,
        armLabelText,
        canonicalLabel,
        canonicalLabelText,
      ) =>
        set((state) => {
          const seg = state.segments.find((s) => s.id === segmentId);
          if (!seg) return;
          seg.arm_actions = {
            ...(seg.arm_actions ?? {}),
            [arm]: {
              label: armLabelText,
            },
          };
          seg.label = canonicalLabel;
          seg.label_text = canonicalLabelText;
          seg.source = "manual";
          state.isDirty = true;
        }),

      updateNarration: (segmentId, narration) =>
        set((state) => {
          const seg = state.segments.find((s) => s.id === segmentId);
          if (!seg) return;
          seg.narration = narration;
          seg.source = "manual";
          state.isDirty = true;
        }),

      setZoom: (preset) =>
        set((state) => {
          state.zoomPreset = preset;
        }),

      setScrollOffset: (px) =>
        set((state) => {
          state.scrollOffset = px;
        }),

      markSaved: (newVersion) =>
        set((state) => {
          state.annotationVersion = newVersion;
          state.isDirty = false;
        }),
    })),
    {
      // Zundo configuration
      limit: 100,
      partialize: (state) => ({
        segments: state.segments,
        selectedSegmentId: state.selectedSegmentId,
      }),
      handleSet: (handleSet) => throttle(handleSet, 300),
    },
  ),
);
