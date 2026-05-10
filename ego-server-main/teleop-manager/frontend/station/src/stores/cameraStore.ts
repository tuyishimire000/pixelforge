/**
 * Zustand store for camera frame state -- updated at 15-30Hz.
 *
 * Separated from doraStore so that high-frequency camera frame updates
 * do not trigger re-renders of status components (connection, lease,
 * recording, teleop).
 */

import { create } from "zustand";
import type { CameraFrame } from "@/lib/tauri";

// ---------------------------------------------------------------------------
// State interface
// ---------------------------------------------------------------------------

export interface CameraState {
  /** Latest frame per camera key (e.g., "wrist_left", "env1") */
  frames: Record<string, CameraFrame>;
  /** Timestamp (ms) of the last frame update per camera */
  lastFrameAt: Record<string, number>;
  /** Merge incoming frames into the map by camera key */
  setFrames: (frameList: CameraFrame[]) => void;
  /** Clear all cached frames (called on disconnect to prevent stale cross-session frames) */
  clearFrames: () => void;
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useCameraStore = create<CameraState>((set) => ({
  frames: {},
  lastFrameAt: {},

  setFrames: (frameList: CameraFrame[]) =>
    set((state) => {
      const newFrames = { ...state.frames };
      const newTimestamps = { ...state.lastFrameAt };
      const now = Date.now();
      let changed = false;
      for (const frame of frameList) {
        const prev = state.frames[frame.camera];
        if (!prev || prev.image !== frame.image) {
          newFrames[frame.camera] = frame;
          changed = true;
        }
        newTimestamps[frame.camera] = now;
      }
      if (!changed) {
        return { lastFrameAt: newTimestamps };
      }
      return {
        frames: newFrames,
        lastFrameAt: newTimestamps,
      };
    }),

  clearFrames: () =>
    set({ frames: {}, lastFrameAt: {} }),
}));
