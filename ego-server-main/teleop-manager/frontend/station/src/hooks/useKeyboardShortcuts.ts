/**
 * App-level keyboard shortcut handler.
 *
 * Shortcuts:
 * - Space: Toggle recording (start/stop), or start/end trial in eval view
 * - Escape: Discard current recording
 * - Ctrl+E: Toggle teleoperation
 * - Ctrl+M: Toggle control mode (teleop/policy) -- requires model loaded
 * - F1: Emergency stop (uses direct command path for max reliability)
 *
 * Trial phase gating:
 * - Space toggles start/end in trial context; disabled during scoring.
 * - Escape, Ctrl+M are DISABLED when trial phase is not "idle".
 * - F1 (E-stop) is NEVER gated -- always works regardless of trial state.
 *
 * Shortcuts are suppressed when focus is in an INPUT, TEXTAREA, or
 * contentEditable element to avoid interfering with text entry.
 *
 * Uses capture phase (third arg = true) to intercept before
 * any other handlers in the DOM.
 */

import { useCallback, useEffect } from "react";
import { useDoraStore } from "@/stores/doraStore";
import { useTrialStore } from "@/stores/trialStore";
import { useTaskStore } from "@/stores/taskStore";
import { commands } from "@/lib/tauri";

export function useKeyboardShortcuts() {
  const handleKeyDown = useCallback((e: KeyboardEvent) => {
    // Do not intercept shortcuts when typing in form fields
    const target = e.target as HTMLElement;
    if (
      target.tagName === "INPUT" ||
      target.tagName === "TEXTAREA" ||
      target.isContentEditable
    ) {
      return;
    }

    // Trial phase gate: check once, used by multiple cases below
    const trialPhase = useTrialStore.getState().phase;

    switch (true) {
      case e.code === "Space": {
        e.preventDefault();
        const state = useDoraStore.getState();
        // Ignore while short-episode confirmation dialog is open
        if (state._shortEpisodeConfirmPending) return;
        const taskContext = useTaskStore.getState().taskContext;

        // Trial (model_eval) context: space toggles start/end trial
        if (taskContext?.task_type === "model_eval") {
          if (trialPhase === "active") {
            useTrialStore.getState().endTrial();
          } else if (trialPhase === "idle") {
            const canStart =
              state.connectionStatus === "connected" &&
              state.leaseHeld &&
              state.modelLoaded &&
              !!taskContext.model_id &&
              state.recordingState === "idle";
            if (canStart) {
              useTrialStore.getState().startTrial();
            }
          }
          // scoring: space does nothing (rubric interaction)
          break;
        }

        // Regular recording: disabled during non-idle trial phases
        if (trialPhase !== "idle") return;
        if (state.isRecording) {
          state.requestStopRecording().catch((err) =>
            console.warn("Stop recording failed:", err)
          );
        } else {
          state.startCurrentRecording().catch((err) =>
            console.warn("Start recording failed:", err)
          );
        }
        break;
      }
      case e.code === "Escape": {
        e.preventDefault();
        // Dismiss short-episode confirmation dialog if open
        if (useDoraStore.getState()._shortEpisodeConfirmPending) {
          useDoraStore.getState().cancelStopConfirm();
          return;
        }
        // Disabled during active trial, and scoring
        if (trialPhase !== "idle") return;
        useDoraStore.getState().discardRecording().catch((err) =>
          console.warn("Discard recording failed:", err)
        );
        break;
      }
      case e.ctrlKey && e.code === "KeyE": {
        e.preventDefault();
        useDoraStore.getState().toggleTeleop().catch((err) =>
          console.warn("Toggle teleop failed:", err)
        );
        break;
      }
      case e.ctrlKey && e.code === "KeyM": {
        e.preventDefault();
        // Disabled during active trial, and scoring
        if (trialPhase !== "idle") return;
        const modeState = useDoraStore.getState();
        if (!modeState.modelLoaded) {
          console.warn("Ctrl+M ignored: no model loaded");
          break;
        }
        modeState.toggleControlMode().catch((err) =>
          console.warn("Toggle control mode failed:", err)
        );
        break;
      }
      case e.code === "F1": {
        e.preventDefault();
        // F1 E-stop is NEVER gated -- always works regardless of trial state
        commands.emergencyStop().catch((err) =>
          console.warn("Emergency stop failed:", err)
        );
        break;
      }
    }
  }, []);

  useEffect(() => {
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [handleKeyDown]);
}
