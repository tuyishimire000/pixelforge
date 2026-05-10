/**
 * Side-effect hook that subscribes to "dora:status" events from Rust
 * and updates the doraStore on each event.
 *
 * On mount: auto-connects to the Dora dataflow Unix socket.
 * On unmount: cleans up the event listener.
 *
 * Auto-reconnect: when the Rust IPC client's reconnect loop exits
 * (status becomes "disconnected") and the user didn't explicitly
 * disconnect, this hook re-sends a Connect command after a short delay
 * so the station keeps trying to reach the dataflow.
 */

import { useEffect } from "react";
import { listen } from "@tauri-apps/api/event";
import { EVENTS, type DoraStatusPayload } from "@/lib/tauri";
import { useDoraStore } from "@/stores/doraStore";
import { useCameraStore } from "@/stores/cameraStore";

const DEFAULT_SOCKET_PATH = "/tmp/dora_teleop_control.sock";

// Auto-reconnect is handled by the Rust IPC client (see ipc_client.rs).

export function useDoraConnection(): void {
  // Subscribe to dora:status events and auto-connect on mount
  useEffect(() => {
    let cancelled = false;

    // Subscribe to "dora:status" events emitted by the Rust IPC client
    const unlistenPromise = listen<DoraStatusPayload>(
      EVENTS.DORA_STATUS,
      (event) => {
        if (!cancelled) {
          useDoraStore.getState().updateFromStatus(event.payload);
        }
      }
    );

    // Auto-connect to the Dora dataflow on mount
    useDoraStore.getState().connect(DEFAULT_SOCKET_PATH).catch((err) => {
      // Gracefully handle cases where Tauri is not available
      // (e.g., running in Vite dev server without Tauri backend)
      console.warn("Failed to auto-connect to Dora:", err);
    });

    return () => {
      cancelled = true;
      unlistenPromise.then((unlisten) => unlisten()).catch(() => {
        // Ignore cleanup errors
      });
    };
  }, []);

  // Track connection transitions to set lease acquiring state.
  // The Rust IPC client auto-acquires the lease on connect/reconnect,
  // so we set leaseAcquiring=true to show pending UI feedback.
  useEffect(() => {
    let prevConnection = useDoraStore.getState().connectionStatus;

    const unsub = useDoraStore.subscribe((state) => {
      const wasConnected = prevConnection === "connected";
      prevConnection = state.connectionStatus;

      if (state.connectionStatus === "connected" && !wasConnected) {
        // Rust auto-acquires lease on connect; set pending state for UI
        if (!state.leaseHeld) {
          useDoraStore.setState({ leaseAcquiring: true });
        }
      }

      // Clear stale camera data on disconnect so a new session with
      // different cameras doesn't briefly show the previous session's frames.
      if (state.connectionStatus === "disconnected" && wasConnected) {
        useCameraStore.getState().clearFrames();
        useDoraStore.setState({ availableCameras: [] });
      }
    });

    return unsub;
  }, []);

  // Auto-reconnect is handled entirely by the Rust IPC client's built-in
  // reconnect loop with exponential backoff. No frontend reconnect logic
  // needed — having both causes double reconnect attempts.
}
