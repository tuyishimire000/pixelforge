/**
 * Pull-based camera frame hook using rAF + invoke.
 *
 * Pattern:
 * 1. Subscribe to "dora:camera_update" event (lightweight notification, no payload)
 * 2. On each notification, debounce via requestAnimationFrame
 * 3. In the rAF callback: call commands.getCameraFrames() to pull latest frames
 * 4. Update the camera store with the new frames
 *
 * Backpressure: cancelAnimationFrame before scheduling a new one ensures
 * we never queue frame pulls. Dropped frames are preferred over queued frames.
 */

import { useEffect, useRef } from "react";
import { listen } from "@tauri-apps/api/event";
import { commands, EVENTS } from "@/lib/tauri";
import { useCameraStore } from "@/stores/cameraStore";

export function useCameraFrames() {
  const rafRef = useRef<number>(0);
  const activeRef = useRef(true);

  useEffect(() => {
    activeRef.current = true;

    const unlisten = listen(EVENTS.CAMERA_UPDATE, () => {
      if (!activeRef.current) return;

      // Cancel any pending rAF to implement backpressure --
      // only the most recent notification triggers a pull.
      cancelAnimationFrame(rafRef.current);

      rafRef.current = requestAnimationFrame(async () => {
        try {
          const frames = await commands.getCameraFrames();
          if (activeRef.current) {
            useCameraStore.getState().setFrames(frames);
          }
        } catch {
          // Silently drop errors -- camera feed should not crash the app.
          // If the IPC is down, the connection status UI will reflect that.
        }
      });
    });

    return () => {
      activeRef.current = false;
      cancelAnimationFrame(rafRef.current);
      unlisten.then((f) => f());
    };
  }, []);
}
