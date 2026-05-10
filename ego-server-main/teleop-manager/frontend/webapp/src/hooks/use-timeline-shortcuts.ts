// Compound keyboard shortcut handler for the annotation timeline editor.
// Handles NLE-style shortcuts: play/pause, frame stepping, 1s jumps,
// split, merge, delete, undo, redo.

import { useEffect, type RefObject } from "react";
import { useTimelineStore } from "@/stores/timeline-store";
import type { VideoPlayerHandle } from "@/components/video/sync-video-player";

/**
 * Register global keyboard shortcuts for the timeline editor.
 * Skips events when the user is focused on an input, textarea, or contentEditable element.
 */
export function useTimelineShortcuts(
  playerRef: RefObject<VideoPlayerHandle | null>,
) {
  useEffect(() => {
    function handler(e: KeyboardEvent) {
      // Skip when editing text fields
      const target = e.target;
      if (
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        (target instanceof HTMLElement && target.isContentEditable)
      ) {
        return;
      }

      const player = playerRef.current;
      const store = useTimelineStore.getState();
      const isMeta = e.metaKey || e.ctrlKey;

      switch (true) {
        // ── Play / Pause ──
        case e.code === "Space": {
          e.preventDefault();
          if (!player) break;
          if (player.isPlaying()) {
            player.pause();
          } else {
            player.play();
          }
          break;
        }

        // ── Frame step (no modifier) ──
        case e.code === "ArrowLeft" && !e.shiftKey && !isMeta: {
          e.preventDefault();
          if (!player) break;
          player.stepFrame(-1);
          // Sync playhead in store
          const timeAfterL = player.getCurrentTime();
          const fps = store.fps || 30;
          store.setPlayheadFrame(Math.round(timeAfterL * fps));
          break;
        }
        case e.code === "ArrowRight" && !e.shiftKey && !isMeta: {
          e.preventDefault();
          if (!player) break;
          player.stepFrame(1);
          const timeAfterR = player.getCurrentTime();
          const fpsR = store.fps || 30;
          store.setPlayheadFrame(Math.round(timeAfterR * fpsR));
          break;
        }

        // ── 1s jump (Shift + Arrow) ──
        case e.code === "ArrowLeft" && e.shiftKey && !isMeta: {
          e.preventDefault();
          if (!player) break;
          const curL = player.getCurrentTime();
          player.seekToTime(Math.max(0, curL - 1));
          const afterJumpL = player.getCurrentTime();
          const fpsJL = store.fps || 30;
          store.setPlayheadFrame(Math.round(afterJumpL * fpsJL));
          break;
        }
        case e.code === "ArrowRight" && e.shiftKey && !isMeta: {
          e.preventDefault();
          if (!player) break;
          const curR = player.getCurrentTime();
          player.seekToTime(curR + 1);
          const afterJumpR = player.getCurrentTime();
          const fpsJR = store.fps || 30;
          store.setPlayheadFrame(Math.round(afterJumpR * fpsJR));
          break;
        }

        // ── Split at playhead ──
        case e.code === "KeyS" && !isMeta && !e.shiftKey: {
          e.preventDefault();
          player?.pause();
          store.splitAtPlayhead();
          break;
        }

        // ── Merge selected ──
        case e.code === "KeyM" && !isMeta && !e.shiftKey: {
          e.preventDefault();
          player?.pause();
          store.mergeSelected();
          break;
        }

        // ── Delete selected ──
        case e.code === "Delete" || e.code === "Backspace": {
          // Only handle if not in an input/textarea (already checked above)
          if (isMeta) break; // Don't capture Ctrl+Backspace
          e.preventDefault();
          player?.pause();
          store.deleteSelected();
          break;
        }

        // ── Undo (Ctrl/Cmd + Z without Shift) ──
        case e.code === "KeyZ" && isMeta && !e.shiftKey: {
          e.preventDefault();
          useTimelineStore.temporal.getState().undo();
          break;
        }

        // ── Redo (Ctrl/Cmd + Shift + Z) ──
        case e.code === "KeyZ" && isMeta && e.shiftKey: {
          e.preventDefault();
          useTimelineStore.temporal.getState().redo();
          break;
        }
      }
    }

    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [playerRef]);
}
