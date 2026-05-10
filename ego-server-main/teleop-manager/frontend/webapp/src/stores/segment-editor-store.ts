// Zustand store for the ego segment editor with Zundo undo/redo.
// Manages draft segments (IN/OUT marks), video sync state, and editing operations.

import { create } from "zustand";
import { temporal } from "zundo";
import { immer } from "zustand/middleware/immer";
import { throttle } from "lodash-es";

// ---- Constants ----

const FRAME_DURATION = 1 / 30;
const SPEED_PRESETS = [0.25, 0.5, 1, 1.5, 2, 4, 10] as const;

// ---- Types ----

export interface DraftSegment {
  id: string;
  start_sec: number;
  end_sec: number;
}

export interface SegmentEditorState {
  // Data
  segments: DraftSegment[];
  episodeId: string | null;
  markStart: number | null;

  // Selection
  selectedIndex: number | null;
  hoveredIndex: number | null;

  // Video sync
  currentTime: number;
  duration: number;
  isPlaying: boolean;
  speed: number;

  // Actions
  initEditor: (episodeId: string, duration?: number) => void;
  setCurrentTime: (time: number) => void;
  setDuration: (duration: number) => void;
  setIsPlaying: (playing: boolean) => void;
  setSpeed: (speed: number) => void;
  setSelectedIndex: (index: number | null) => void;
  setHoveredIndex: (index: number | null) => void;
  setMarkStart: (time: number | null) => void;

  // Segment mutations
  commitMark: (endTime?: number) => void;
  addWholeEpisode: () => void;
  splitAtPlayhead: () => void;
  mergeWithNext: () => void;
  deleteSelected: () => void;
  snapStart: (time: number) => void;
  snapEnd: (time: number) => void;
  nudgeBoundary: (direction: -1 | 1) => void;
  clearAll: () => void;
  clearSegments: () => void;

  // Navigation
  selectNext: () => void;
  selectPrev: () => void;

  // Speed cycling
  cycleSpeed: () => void;

  // Payload
  getExtractPayload: () => Array<{ start_s: number; end_s: number }>;
}

// ---- Helpers ----

function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

function sortSegments(segments: DraftSegment[]): DraftSegment[] {
  return [...segments].sort((a, b) => a.start_sec - b.start_sec);
}

function getDraftKey(episodeId: string): string {
  return `ego-draft-${episodeId}`;
}

function getTimeKey(episodeId: string): string {
  return `ego-time-${episodeId}`;
}

// ---- Store ----

export const useSegmentEditorStore = create<SegmentEditorState>()(
  temporal(
    immer((set, get) => ({
      // Data defaults
      segments: [],
      episodeId: null,
      markStart: null,

      // Selection defaults
      selectedIndex: null,
      hoveredIndex: null,

      // Video sync defaults
      currentTime: 0,
      duration: 0,
      isPlaying: false,
      speed: 10,

      // ── Init ──

      initEditor: (episodeId, duration) =>
        set((state) => {
          state.episodeId = episodeId;
          state.markStart = null;
          state.selectedIndex = null;
          state.hoveredIndex = null;
          state.currentTime = 0;
          state.duration = duration ?? 0;
          state.isPlaying = false;
          state.speed = 10;

          // Restore segments from localStorage
          try {
            const saved = localStorage.getItem(getDraftKey(episodeId));
            if (saved) {
              const parsed = JSON.parse(saved);
              if (Array.isArray(parsed) && parsed.length > 0) {
                state.segments = sortSegments(parsed);
              } else {
                state.segments = [];
              }
            } else {
              state.segments = [];
            }
          } catch {
            state.segments = [];
          }

          // Restore playhead position
          try {
            const savedTime = localStorage.getItem(getTimeKey(episodeId));
            if (savedTime) {
              const t = parseFloat(savedTime);
              if (isFinite(t) && t > 0) {
                state.currentTime = t;
              }
            }
          } catch {
            // ignore
          }
        }),

      // ── Video sync setters ──

      setCurrentTime: (time) =>
        set((state) => {
          state.currentTime = time;

          // Auto-select segment under playhead
          if (state.segments.length > 0) {
            const sel = state.selectedIndex;
            // Skip if currently selected segment already contains the playhead
            if (
              sel !== null &&
              sel >= 0 &&
              sel < state.segments.length
            ) {
              const cur = state.segments[sel]!;
              if (time >= cur.start_sec && time <= cur.end_sec) return;
            }
            const idx = state.segments.findIndex(
              (s) => time >= s.start_sec && time <= s.end_sec,
            );
            if (idx !== -1) {
              state.selectedIndex = idx;
            }
          }
        }),

      setDuration: (duration) =>
        set((state) => {
          state.duration = duration;
        }),

      setIsPlaying: (playing) =>
        set((state) => {
          state.isPlaying = playing;
        }),

      setSpeed: (speed) =>
        set((state) => {
          state.speed = speed;
        }),

      setSelectedIndex: (index) =>
        set((state) => {
          state.selectedIndex = index;
        }),

      setHoveredIndex: (index) =>
        set((state) => {
          state.hoveredIndex = index;
        }),

      setMarkStart: (time) =>
        set((state) => {
          state.markStart = time;
        }),

      // ── Segment mutations ──

      commitMark: (endTime?: number) =>
        set((state) => {
          if (state.markStart === null) return;
          const end = endTime ?? state.currentTime;
          if (end <= state.markStart) return;

          const newSeg: DraftSegment = {
            id: generateId(),
            start_sec: state.markStart,
            end_sec: end,
          };

          state.segments = sortSegments([...state.segments, newSeg]);
          const newIdx = state.segments.findIndex(
            (s) => s.id === newSeg.id,
          );
          state.selectedIndex = newIdx >= 0 ? newIdx : null;
          state.markStart = null;
        }),

      addWholeEpisode: () =>
        set((state) => {
          if (state.duration <= 0) return;
          state.segments = [
            {
              id: generateId(),
              start_sec: 0,
              end_sec: state.duration,
            },
          ];
          state.selectedIndex = 0;
        }),

      splitAtPlayhead: () =>
        set((state) => {
          const time = state.currentTime;
          const idx = state.segments.findIndex(
            (s) => time > s.start_sec && time < s.end_sec,
          );
          if (idx === -1) return;

          const seg = state.segments[idx]!;
          const secondId = generateId();
          const first: DraftSegment = {
            id: seg.id,
            start_sec: seg.start_sec,
            end_sec: time,
          };
          const second: DraftSegment = {
            id: secondId,
            start_sec: time,
            end_sec: seg.end_sec,
          };

          const newSegs = [...state.segments];
          newSegs.splice(idx, 1, first, second);
          state.segments = sortSegments(newSegs);
          const newIdx = state.segments.findIndex((s) => s.id === secondId);
          state.selectedIndex = newIdx >= 0 ? newIdx : null;
        }),

      mergeWithNext: () =>
        set((state) => {
          const sel = state.selectedIndex;
          if (sel === null || sel < 0 || sel >= state.segments.length - 1) return;

          const current = state.segments[sel]!;
          const next = state.segments[sel + 1]!;
          const merged: DraftSegment = {
            id: current.id,
            start_sec: Math.min(current.start_sec, next.start_sec),
            end_sec: Math.max(current.end_sec, next.end_sec),
          };

          const newSegs = state.segments.filter(
            (_, i) => i !== sel && i !== sel + 1,
          );
          state.segments = sortSegments([...newSegs, merged]);
          const newIdx = state.segments.findIndex((s) => s.id === merged.id);
          state.selectedIndex = newIdx >= 0 ? newIdx : null;
        }),

      deleteSelected: () =>
        set((state) => {
          const sel = state.selectedIndex;
          if (sel === null || sel < 0 || sel >= state.segments.length) return;

          state.segments.splice(sel, 1);
          if (state.segments.length === 0) {
            state.selectedIndex = null;
          } else {
            state.selectedIndex = Math.min(sel, state.segments.length - 1);
          }
        }),

      snapStart: (time) =>
        set((state) => {
          const sel = state.selectedIndex;
          if (sel === null || sel < 0 || sel >= state.segments.length) return;
          const seg = state.segments[sel]!;
          seg.start_sec = Math.min(time, seg.end_sec - FRAME_DURATION);
          state.segments = sortSegments([...state.segments]);
          // Re-find after sort
          const newIdx = state.segments.findIndex((s) => s.id === seg.id);
          state.selectedIndex = newIdx >= 0 ? newIdx : null;
        }),

      snapEnd: (time) =>
        set((state) => {
          const sel = state.selectedIndex;
          if (sel === null || sel < 0 || sel >= state.segments.length) return;
          const seg = state.segments[sel]!;
          seg.end_sec = Math.min(
            state.duration,
            Math.max(time, seg.start_sec + FRAME_DURATION),
          );
          state.segments = sortSegments([...state.segments]);
          const newIdx = state.segments.findIndex((s) => s.id === seg.id);
          state.selectedIndex = newIdx >= 0 ? newIdx : null;
        }),

      nudgeBoundary: (direction) =>
        set((state) => {
          const sel = state.selectedIndex;
          if (sel === null || sel < 0 || sel >= state.segments.length) return;
          const seg = state.segments[sel]!;
          const time = state.currentTime;
          const distToStart = Math.abs(time - seg.start_sec);
          const distToEnd = Math.abs(time - seg.end_sec);

          if (distToStart <= distToEnd) {
            const newStart = seg.start_sec + direction * FRAME_DURATION;
            if (newStart >= seg.end_sec - FRAME_DURATION) return;
            seg.start_sec = Math.max(0, newStart);
          } else {
            const newEnd = seg.end_sec + direction * FRAME_DURATION;
            if (newEnd <= seg.start_sec + FRAME_DURATION) return;
            seg.end_sec = Math.min(state.duration, newEnd);
          }
          state.segments = sortSegments([...state.segments]);
          const newIdx = state.segments.findIndex((s) => s.id === seg.id);
          state.selectedIndex = newIdx >= 0 ? newIdx : null;
        }),

      clearAll: () =>
        set((state) => {
          state.segments = [];
          state.selectedIndex = null;
          state.markStart = null;
          if (state.episodeId) {
            localStorage.removeItem(getTimeKey(state.episodeId));
          }
        }),

      clearSegments: () =>
        set((state) => {
          state.segments = [];
          state.selectedIndex = null;
          if (state.episodeId) {
            localStorage.removeItem(getTimeKey(state.episodeId));
          }
        }),

      // ── Navigation ──

      selectNext: () =>
        set((state) => {
          if (state.segments.length === 0) return;
          if (state.selectedIndex === null) {
            state.selectedIndex = 0;
          } else {
            state.selectedIndex =
              (state.selectedIndex + 1) % state.segments.length;
          }
        }),

      selectPrev: () =>
        set((state) => {
          if (state.segments.length === 0) return;
          if (state.selectedIndex === null) {
            state.selectedIndex = state.segments.length - 1;
          } else {
            state.selectedIndex =
              (state.selectedIndex - 1 + state.segments.length) %
              state.segments.length;
          }
        }),

      // ── Speed ──

      cycleSpeed: () =>
        set((state) => {
          const idx = SPEED_PRESETS.indexOf(
            state.speed as (typeof SPEED_PRESETS)[number],
          );
          state.speed =
            SPEED_PRESETS[(idx + 1) % SPEED_PRESETS.length]!;
        }),

      // ── Payload ──

      getExtractPayload: () => {
        const { segments } = get();
        return segments.map((s) => ({
          start_s: s.start_sec,
          end_s: s.end_sec,
        }));
      },
    })),
    {
      // Zundo configuration — only track segment data and selection
      limit: 100,
      partialize: (state) => ({
        segments: state.segments,
        selectedIndex: state.selectedIndex,
      }),
      handleSet: (handleSet) => throttle(handleSet, 300),
    },
  ),
);

// ── localStorage auto-save ──

useSegmentEditorStore.subscribe((state, prevState) => {
  if (
    state.episodeId &&
    state.segments !== prevState.segments
  ) {
    const key = getDraftKey(state.episodeId);
    if (state.segments.length > 0) {
      localStorage.setItem(key, JSON.stringify(state.segments));
    } else {
      localStorage.removeItem(key);
    }
  }
});

// ── Playhead position auto-save (throttled to every 2s) ──

const savePlayheadTime = throttle((episodeId: string, time: number) => {
  localStorage.setItem(getTimeKey(episodeId), String(time));
}, 2000);

useSegmentEditorStore.subscribe((state, prevState) => {
  if (
    state.episodeId &&
    state.currentTime !== prevState.currentTime &&
    state.currentTime > 0
  ) {
    savePlayheadTime(state.episodeId, state.currentTime);
  }
});
