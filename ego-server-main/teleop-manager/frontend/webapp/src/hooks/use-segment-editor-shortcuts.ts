// Compound keyboard shortcut handler for the ego segment editor.
// Handles NLE-style shortcuts: I/O marks, split, merge, delete, nudge,
// J/K/L shuttle, frame step, undo/redo, navigation.

import { useEffect, useRef, type RefObject } from "react";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";

const FRAME_DURATION = 1 / 30;
const SHUTTLE_SPEEDS = [0.25, 0.5, 1, 2, 4, 10];

/**
 * Register global keyboard shortcuts for the segment editor.
 * Returns a ref to the showShortcuts toggle for the overlay.
 */
export function useSegmentEditorShortcuts(
  videoRef: RefObject<HTMLVideoElement | null>,
  onToggleShortcuts: () => void,
) {
  const shuttleLevel = useRef(0);

  useEffect(() => {
    function handler(e: KeyboardEvent) {
      // Skip when editing text fields, but allow range inputs (scrub bar)
      const target = e.target;
      if (
        target instanceof HTMLInputElement &&
        target.type === "range"
      ) {
        // Range inputs: only intercept shortcuts, let arrow keys etc. through
        if (e.code !== "Space") return;
      } else if (
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        (target instanceof HTMLElement && target.isContentEditable)
      ) {
        return;
      }

      const store = useSegmentEditorStore.getState();
      const video = videoRef.current;
      const isMeta = e.metaKey || e.ctrlKey;

      switch (true) {
        // ── Undo (Ctrl+Z) ──
        case e.code === "KeyZ" && isMeta && !e.shiftKey: {
          e.preventDefault();
          useSegmentEditorStore.temporal.getState().undo();
          break;
        }

        // ── Redo (Ctrl+Shift+Z) ──
        case e.code === "KeyZ" && isMeta && e.shiftKey: {
          e.preventDefault();
          useSegmentEditorStore.temporal.getState().redo();
          break;
        }

        // ── Clear all (Ctrl+X) ──
        case e.code === "KeyX" && isMeta: {
          e.preventDefault();
          if (store.segments.length > 0) {
            store.clearAll();
          }
          break;
        }

        // Skip remaining if meta is held (browser shortcuts)
        case isMeta:
          return;

        // ── Play / Pause ──
        case e.code === "Space": {
          e.preventDefault();
          if (!video) break;
          if (video.paused) {
            video.play();
          } else {
            video.pause();
          }
          break;
        }

        // ── Mark In (I) / Snap Start (Shift+I) ──
        case e.code === "KeyI" && e.shiftKey: {
          e.preventDefault();
          if (video) store.snapStart(video.currentTime);
          break;
        }
        case e.code === "KeyI" && !e.shiftKey: {
          e.preventDefault();
          if (video) store.setMarkStart(video.currentTime);
          break;
        }

        // ── Mark Out (O) / Snap End (Shift+O) ──
        case e.code === "KeyO" && e.shiftKey: {
          e.preventDefault();
          if (video) store.snapEnd(video.currentTime);
          break;
        }
        case e.code === "KeyO" && !e.shiftKey: {
          e.preventDefault();
          store.commitMark(video?.currentTime);
          break;
        }

        // ── Split at playhead (S) ──
        case e.code === "KeyS" && !e.shiftKey: {
          e.preventDefault();
          video?.pause();
          store.splitAtPlayhead();
          break;
        }

        // ── Merge with next (M) ──
        case e.code === "KeyM" && !e.shiftKey: {
          e.preventDefault();
          video?.pause();
          store.mergeWithNext();
          break;
        }

        // ── Delete selected (X / Delete / Backspace) ──
        case e.code === "KeyX" && !e.shiftKey:
        case e.code === "Delete":
        case e.code === "Backspace": {
          if (store.selectedIndex !== null) {
            e.preventDefault();
            video?.pause();
            store.deleteSelected();
          }
          break;
        }

        // ── Nudge boundary (< / >) ──
        case e.code === "Comma" && e.shiftKey: {
          // '<' key
          e.preventDefault();
          store.nudgeBoundary(-1);
          break;
        }
        case e.code === "Period" && e.shiftKey: {
          // '>' key
          e.preventDefault();
          store.nudgeBoundary(1);
          break;
        }

        // ── Frame step (,) / (.) without shift ──
        case e.code === "Comma" && !e.shiftKey: {
          e.preventDefault();
          if (!video) break;
          if (!video.paused) video.pause();
          video.currentTime = Math.max(
            0,
            video.currentTime - FRAME_DURATION,
          );
          store.setCurrentTime(video.currentTime);
          break;
        }
        case e.code === "Period" && !e.shiftKey: {
          e.preventDefault();
          if (!video) break;
          if (!video.paused) video.pause();
          video.currentTime = Math.min(
            video.duration || 0,
            video.currentTime + FRAME_DURATION,
          );
          store.setCurrentTime(video.currentTime);
          break;
        }

        // ── Arrow keys: plain = 5s seek, Shift = frame step ──
        case e.code === "ArrowLeft" && e.shiftKey: {
          e.preventDefault();
          if (!video) break;
          if (!video.paused) video.pause();
          video.currentTime = Math.max(0, video.currentTime - FRAME_DURATION);
          store.setCurrentTime(video.currentTime);
          break;
        }
        case e.code === "ArrowRight" && e.shiftKey: {
          e.preventDefault();
          if (!video) break;
          if (!video.paused) video.pause();
          video.currentTime = Math.min(
            video.duration || 0,
            video.currentTime + FRAME_DURATION,
          );
          store.setCurrentTime(video.currentTime);
          break;
        }
        case e.code === "ArrowLeft" && !e.shiftKey: {
          e.preventDefault();
          if (!video) break;
          video.currentTime = Math.max(0, video.currentTime - 5);
          store.setCurrentTime(video.currentTime);
          break;
        }
        case e.code === "ArrowRight" && !e.shiftKey: {
          e.preventDefault();
          if (!video) break;
          video.currentTime = Math.min(
            video.duration || 0,
            video.currentTime + 5,
          );
          store.setCurrentTime(video.currentTime);
          break;
        }

        // ── J/K/L shuttle ──
        case e.code === "KeyL": {
          e.preventDefault();
          if (!video) break;
          const cur = shuttleLevel.current;
          if (cur <= 0) {
            shuttleLevel.current = 1;
          } else {
            shuttleLevel.current = Math.min(cur + 1, SHUTTLE_SPEEDS.length);
          }
          const spd = SHUTTLE_SPEEDS[shuttleLevel.current - 1]!;
          video.playbackRate = spd;
          store.setSpeed(spd);
          if (video.paused) video.play();
          break;
        }
        case e.code === "KeyJ": {
          e.preventDefault();
          if (!video) break;
          const cur = shuttleLevel.current;
          if (cur >= 2) {
            shuttleLevel.current = cur - 1;
            const spd = SHUTTLE_SPEEDS[shuttleLevel.current - 1]!;
            video.playbackRate = spd;
            store.setSpeed(spd);
          } else {
            if (!video.paused) video.pause();
            shuttleLevel.current = 0;
            video.currentTime = Math.max(0, video.currentTime - FRAME_DURATION);
            store.setCurrentTime(video.currentTime);
          }
          break;
        }
        case e.code === "KeyK": {
          e.preventDefault();
          if (!video) break;
          shuttleLevel.current = 0;
          if (!video.paused) video.pause();
          break;
        }

        // ── Whole episode (W) ──
        case e.code === "KeyW" && !e.shiftKey: {
          e.preventDefault();
          store.addWholeEpisode();
          break;
        }

        // ── Home / End ──
        case e.code === "Home": {
          e.preventDefault();
          if (!video) break;
          video.currentTime = 0;
          store.setCurrentTime(0);
          break;
        }
        case e.code === "End": {
          e.preventDefault();
          if (!video) break;
          video.currentTime = video.duration || 0;
          store.setCurrentTime(video.currentTime);
          break;
        }

        // ── Tab / Shift+Tab: navigate segments ──
        case e.code === "Tab" && !e.shiftKey: {
          e.preventDefault();
          store.selectNext();
          // Seek to segment start
          const nextState = useSegmentEditorStore.getState();
          if (nextState.selectedIndex !== null && video) {
            const seg = nextState.segments[nextState.selectedIndex];
            if (seg) video.currentTime = seg.start_sec;
          }
          break;
        }
        case e.code === "Tab" && e.shiftKey: {
          e.preventDefault();
          store.selectPrev();
          const nextState = useSegmentEditorStore.getState();
          if (nextState.selectedIndex !== null && video) {
            const seg = nextState.segments[nextState.selectedIndex];
            if (seg) video.currentTime = seg.start_sec;
          }
          break;
        }

        // ── Escape: deselect + cancel mark (only if active) ──
        case e.code === "Escape": {
          if (store.markStart !== null || store.selectedIndex !== null) {
            e.preventDefault();
            store.setSelectedIndex(null);
            store.setMarkStart(null);
          }
          // If nothing active, don't prevent default — page Escape handler can navigate
          break;
        }

        // ── ? toggle shortcuts overlay ──
        case e.code === "Slash" && e.shiftKey: {
          e.preventDefault();
          onToggleShortcuts();
          break;
        }
      }
    }

    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [videoRef, onToggleShortcuts]);
}
