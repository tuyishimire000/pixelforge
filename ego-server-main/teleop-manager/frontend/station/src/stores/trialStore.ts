/**
 * Zustand store for the eval trial state machine.
 *
 * Orchestrates the full trial lifecycle:
 *   idle -> active -> scoring -> idle
 *
 * Result (success/failure) and progress are auto-derived by the API from
 * condition responses — no operator judgment prompt needed.
 *
 * Handles compound start/stop actions, reacts to E-stop/timeout/policy-error,
 * tracks intervention events, and manages phase transitions.
 *
 * Cross-store subscriptions:
 * - doraStore.controlMode: detects E-stop (policy -> teleop while active)
 * - doraStore.loadingStage: detects inference/policy errors
 *
 * Timer uses absolute timestamps (Date.now() - startTime) to avoid drift.
 * First-termination-wins guard: all termination handlers check phase === "active".
 */

import { create } from "zustand";
import { subscribeWithSelector } from "zustand/middleware";
import { useEffect } from "react";
import { commands } from "@/lib/tauri";
import type { EpisodeRecord } from "@/lib/tauri";
import { useDoraStore } from "@/stores/doraStore";
import { useTaskStore } from "@/stores/taskStore";
import { sanitizeDatasetName } from "@/lib/utils";
import type { EvalCondition, ConditionValue } from "@/components/condition-row";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface InterventionEvent {
  type: string;
  timestamp: number;
  reason?: string;
}

export interface EvalCriteria {
  schema_version: number;
  conditions: EvalCondition[];
  success_rule: string;
  trial_timeout_secs: number | null;
  notes_required: boolean;
  notes_prompt: string;
}

export interface TrialState {
  // State machine phase
  phase: "idle" | "active" | "scoring";

  // Current trial data
  trialId: string | null;
  trialIndex: number; // 1-based display index
  startTime: number | null; // Date.now() ms
  timeoutSecs: number | null;
  remainingSecs: number | null;

  // Termination context
  terminationReason: "operator" | "estop" | "timeout" | "policy_error" | null;
  errorMessage: string | null;

  // Eval criteria (from task eval_criteria)
  evalCriteria: EvalCriteria | null;

  // Condition responses (operator fills during scoring)
  conditionResponses: Record<string, ConditionValue>;

  // Episode data (for video replay on scoring page)
  episodeDatasetPath: string | null;
  episodeCameras: string[];
  episodeIndex: number | null;

  // Intervention events accumulator
  interventionEvents: InterventionEvent[];

  // Actions
  initFromTaskContext: () => void;
  startTrial: () => Promise<void>;
  endTrial: () => Promise<void>;
  handleEstop: () => void;
  handleTimeout: () => void;
  handlePolicyError: (errorMsg: string) => void;
  setConditionValue: (conditionId: string, value: ConditionValue) => void;
  submitConditions: (notes: string) => Promise<void>;
  tickTimer: () => void;
  cleanup: () => void;

  // Derived getters
  getRequiredConditions: () => EvalCondition[];
  getObservationConditions: () => EvalCondition[];
  getStagesPassed: () => number;
  getStagesTotal: () => number;
  getDerivedResult: () => "success" | "failure" | null;
  getAllRequiredAnswered: () => boolean;
}

// ---------------------------------------------------------------------------
// Module-level unsubscribe functions (not in state)
// ---------------------------------------------------------------------------

let unsubControlMode: (() => void) | null = null;
let unsubLoadingStage: (() => void) | null = null;
let _timerInterval: ReturnType<typeof setInterval> | null = null;
let _startTrialPending = false;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Parse eval_criteria JSONB into an EvalCriteria, returning null on failure. */
function parseEvalCriteria(
  evalCriteria: Record<string, unknown> | null | undefined,
): EvalCriteria | null {
  if (!evalCriteria || typeof evalCriteria !== "object") return null;
  try {
    const version = typeof evalCriteria.schema_version === "number" ? evalCriteria.schema_version : 1;
    if (version !== 2) return null; // Only support v2 conditions
    return {
      schema_version: 2,
      conditions: Array.isArray(evalCriteria.conditions)
        ? (evalCriteria.conditions as EvalCondition[])
        : [],
      success_rule: typeof evalCriteria.success_rule === "string" ? evalCriteria.success_rule : "all_required",
      trial_timeout_secs:
        typeof evalCriteria.trial_timeout_secs === "number" ? evalCriteria.trial_timeout_secs : null,
      notes_required: typeof evalCriteria.notes_required === "boolean" ? evalCriteria.notes_required : false,
      notes_prompt: typeof evalCriteria.notes_prompt === "string" ? evalCriteria.notes_prompt : "",
    };
  } catch {
    return null;
  }
}

/** Clear the module-level timer interval if it exists. */
function clearTimer(): void {
  if (_timerInterval !== null) {
    clearInterval(_timerInterval);
    _timerInterval = null;
  }
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useTrialStore = create<TrialState>()(
  subscribeWithSelector((set, get) => ({
    // -- Defaults --
    phase: "idle",
    trialId: null,
    trialIndex: 1,
    startTime: null,
    timeoutSecs: null,
    remainingSecs: null,
    terminationReason: null,
    errorMessage: null,
    evalCriteria: null,
    conditionResponses: {},
    episodeDatasetPath: null,
    episodeCameras: [],
    episodeIndex: null,
    interventionEvents: [],

    // -- Derived getters --

    getRequiredConditions: () => {
      const ec = get().evalCriteria;
      if (!ec) return [];
      return ec.conditions
        .filter((c) => c.required_for_success)
        .sort((a, b) => a.order - b.order);
    },

    getObservationConditions: () => {
      const ec = get().evalCriteria;
      if (!ec) return [];
      return ec.conditions
        .filter((c) => !c.required_for_success)
        .sort((a, b) => a.order - b.order);
    },

    getStagesPassed: () => {
      const required = get().getRequiredConditions();
      const responses = get().conditionResponses;
      return required.filter((c) => responses[c.id] === true).length;
    },

    getStagesTotal: () => get().getRequiredConditions().length,

    getDerivedResult: () => {
      const required = get().getRequiredConditions();
      const responses = get().conditionResponses;
      // Only derive if all required are answered
      const allAnswered = required.every((c) => responses[c.id] === true || responses[c.id] === false);
      if (!allAnswered) return null;
      const allPass = required.every((c) => responses[c.id] === true);
      return allPass ? "success" : "failure";
    },

    getAllRequiredAnswered: () => {
      const required = get().getRequiredConditions();
      const responses = get().conditionResponses;
      return required.every((c) => responses[c.id] === true || responses[c.id] === false);
    },

    // -- Actions --

    initFromTaskContext: () => {
      // Clear any stale timer from a previous trial that wasn't properly cleaned up
      clearTimer();

      const taskContext = useTaskStore.getState().taskContext;
      if (!taskContext) return;

      const evalCriteria = parseEvalCriteria(taskContext.eval_criteria);
      const trialIndex = (taskContext.completed_trials ?? 0) + 1;
      const timeoutSecs = evalCriteria?.trial_timeout_secs ?? null;

      set({
        evalCriteria,
        trialIndex,
        timeoutSecs,
        phase: "idle",
        trialId: null,
        startTime: null,
        remainingSecs: null,
        terminationReason: null,
        errorMessage: null,
        conditionResponses: {},
        interventionEvents: [],
        episodeDatasetPath: null,
        episodeCameras: [],
        episodeIndex: null,
      });
    },

    startTrial: async () => {
      const state = get();
      if (state.phase !== "idle" || _startTrialPending) return;
      _startTrialPending = true;

      const taskContext = useTaskStore.getState().taskContext;
      if (!taskContext) {
        console.error("Cannot start trial: no task context");
        _startTrialPending = false;
        return;
      }

      if (!taskContext.model_id) {
        console.error("Cannot start trial: no model_id on task context");
        _startTrialPending = false;
        return;
      }

      const doraState = useDoraStore.getState();
      const datasetName = sanitizeDatasetName(
        taskContext.dataset_name || taskContext.task_description || "unnamed-eval",
      );
      const episodeDatasetPath = doraState.defaultRecordingPath
        ? `${doraState.defaultRecordingPath}/${datasetName}`
        : datasetName;
      const episodeCameras = doraState.availableCameras;
      const episodeIndex = useTaskStore.getState().currentEpisodeIndex;

      let trialId: string | null = null;

      try {
        const trialResponse = await commands.createTrial({
          collectionId: taskContext.collection_id,
          modelId: taskContext.model_id,
          trialIndex: state.trialIndex,
        });
        trialId = trialResponse.id;

        set({
          phase: "active",
          trialId,
          startTime: Date.now(),
          conditionResponses: {},
          episodeDatasetPath,
          episodeCameras,
          episodeIndex,
          interventionEvents: [{ type: "trial_start", timestamp: Date.now() }],
        });

        await useTaskStore.getState().startTaskRecording();
        await commands.setControlMode("policy");

        _timerInterval = setInterval(() => {
          useTrialStore.getState().tickTimer();
        }, 100);
      } catch (err) {
        if (trialId) {
          try {
            await commands.updateTrial({
              trialId,
              result: "error",
              notes: `Failed to start: ${err instanceof Error ? err.message : String(err)}`,
            });
          } catch (rollbackErr) {
            console.error("Trial rollback failed:", rollbackErr);
          }
        }

        clearTimer();

        set({
          phase: "idle",
          trialId: null,
          startTime: null,
          conditionResponses: {},
          interventionEvents: [],
          episodeDatasetPath: null,
          episodeCameras: [],
          episodeIndex: null,
        });

        console.error("startTrial failed:", err);
        throw err;
      } finally {
        _startTrialPending = false;
      }
    },

    endTrial: async () => {
      const state = get();
      if (state.phase !== "active") return;

      clearTimer();

      set({
        phase: "scoring",
        terminationReason: "operator",
        interventionEvents: [
          ...state.interventionEvents,
          { type: "trial_end", timestamp: Date.now(), reason: "operator" },
        ],
      });

      try {
        await commands.stopRecording();
      } catch (err) {
        console.error("stopRecording failed during endTrial:", err);
      }
      try {
        await commands.setControlMode("teleop");
      } catch (err) {
        console.error("setControlMode failed during endTrial:", err);
      }
    },

    handleEstop: () => {
      const state = get();
      if (state.phase !== "active") return;

      clearTimer();

      set({
        phase: "scoring",
        terminationReason: "estop",
        interventionEvents: [
          ...state.interventionEvents,
          { type: "estop", timestamp: Date.now() },
        ],
      });

      commands.stopRecording().catch((err) => {
        console.error("stopRecording failed during handleEstop:", err);
      });
    },

    handleTimeout: () => {
      const state = get();
      if (state.phase !== "active") return;

      clearTimer();

      set({
        phase: "scoring",
        terminationReason: "timeout",
        remainingSecs: 0,
        interventionEvents: [
          ...state.interventionEvents,
          { type: "timeout", timestamp: Date.now() },
        ],
      });

      commands.stopRecording().catch((err) => {
        console.error("stopRecording failed during handleTimeout:", err);
      });
      commands.setControlMode("teleop").catch((err) => {
        console.error("setControlMode failed during handleTimeout:", err);
      });
    },

    handlePolicyError: (errorMsg: string) => {
      const state = get();
      if (state.phase !== "active") return;

      clearTimer();

      set({
        phase: "scoring",
        terminationReason: "policy_error",
        errorMessage: errorMsg,
        interventionEvents: [
          ...state.interventionEvents,
          { type: "policy_error", timestamp: Date.now(), reason: errorMsg },
        ],
      });

      commands.stopRecording().catch((err) => {
        console.error("stopRecording failed during handlePolicyError:", err);
      });
    },

    setConditionValue: (conditionId: string, value: ConditionValue) => {
      set((state) => ({
        conditionResponses: { ...state.conditionResponses, [conditionId]: value },
      }));
    },

    submitConditions: async (notes: string) => {
      const state = get();
      if (!state.trialId || !state.startTime) {
        console.error("submitConditions: missing required state");
        return;
      }

      const durationSecs = (Date.now() - state.startTime) / 1000;

      // Build condition responses for API
      const conditionsPayload: Record<string, { value: ConditionValue; label?: string }> = {};
      const allConditions = state.evalCriteria?.conditions ?? [];
      for (const cond of allConditions) {
        const val = state.conditionResponses[cond.id];
        if (val !== undefined && val !== null) {
          conditionsPayload[cond.id] = { value: val, label: cond.label };
        }
      }

      // PATCH trial — API auto-derives result and progress from conditions
      await commands.updateTrial({
        trialId: state.trialId,
        durationSecs,
        metrics: {
          schema_version: 2,
          conditions: conditionsPayload,
          stages_passed: state.getStagesPassed(),
          stages_total: state.getStagesTotal(),
        },
        interventionCount: state.interventionEvents.filter((e) => e.type === "estop").length,
        interventionEvents: { events: state.interventionEvents },
        notes: notes || undefined,
      });

      // Wait for recording to finalize (max 30s) — event-driven, zero CPU
      if (useDoraStore.getState().recordingState !== "idle") {
        await new Promise<void>((resolve) => {
          const timeout = setTimeout(() => { unsub(); resolve(); }, 30_000);
          const unsub = useDoraStore.subscribe(
            (s) => s.recordingState,
            (recordingState) => {
              if (recordingState === "idle") {
                clearTimeout(timeout);
                unsub();
                resolve();
              }
            },
          );
        });
      }

      // Skip episode finalization if the recorder reported an error — data
      // files were not written (or are incomplete).
      const recError = useDoraStore.getState().recordingError;
      if (recError) {
        console.error("[TrialStore] Recording failed, skipping episode link:", recError);
      }

      // Link episode
      let episodeRecord: EpisodeRecord | null = null;
      if (!recError && state.episodeIndex !== null && state.episodeDatasetPath) {
        const taskContext = useTaskStore.getState().taskContext;
        const doraState = useDoraStore.getState();

        try {
          const selectedCollection = useTaskStore.getState().selectedCollection;
          episodeRecord = await commands.finalizeEpisode({
            episodeIndex: state.episodeIndex,
            collectionId: taskContext?.collection_id ?? selectedCollection?.id ?? "",
            datasetPath: sanitizeDatasetName(
              taskContext?.dataset_name || taskContext?.task_description || "unnamed-eval",
            ),
            durationSecs: doraState.durationSecs || durationSecs,
            frameCount: doraState.frameCount || 0,
          });

          useTaskStore.getState().advanceEpisodeIndex(state.episodeIndex!);
          await useTaskStore.getState().loadEpisodes(taskContext?.collection_id);
          await useTaskStore.getState().refreshCollections();
        } catch (err) {
          console.error("Episode finalization failed:", err);
        }
      }

      if (episodeRecord && state.trialId) {
        try {
          await commands.updateTrial({
            trialId: state.trialId,
            episodeId: episodeRecord.id,
          });
        } catch (err) {
          console.warn("Failed to link episode to trial:", err);
        }
      }

      // Reset for next trial
      set({
        phase: "idle",
        trialId: null,
        trialIndex: state.trialIndex + 1,
        startTime: null,
        remainingSecs: null,
        terminationReason: null,
        errorMessage: null,
        conditionResponses: {},
        interventionEvents: [],
        episodeDatasetPath: null,
        episodeCameras: [],
        episodeIndex: null,
      });
    },

    tickTimer: () => {
      const { phase, startTime, timeoutSecs } = get();
      // Safety: auto-clear if timer fires outside "active" phase
      if (phase !== "active") {
        clearTimer();
        return;
      }
      if (startTime === null || timeoutSecs === null) return;

      const remaining = timeoutSecs - (Date.now() - startTime) / 1000;
      if (remaining <= 0) {
        get().handleTimeout();
      } else {
        set({ remainingSecs: Math.max(0, remaining) });
      }
    },

    cleanup: () => {
      clearTimer();

      if (unsubControlMode) {
        unsubControlMode();
        unsubControlMode = null;
      }
      if (unsubLoadingStage) {
        unsubLoadingStage();
        unsubLoadingStage = null;
      }

      set({
        phase: "idle",
        trialId: null,
        startTime: null,
        timeoutSecs: null,
        remainingSecs: null,
        terminationReason: null,
        errorMessage: null,
        evalCriteria: null,
        conditionResponses: {},
        interventionEvents: [],
        episodeDatasetPath: null,
        episodeCameras: [],
        episodeIndex: null,
      });
    },
  })),
);

// ---------------------------------------------------------------------------
// Cross-store subscriptions
// ---------------------------------------------------------------------------

export function initTrialSubscriptions(): void {
  if (unsubControlMode) unsubControlMode();
  if (unsubLoadingStage) unsubLoadingStage();

  unsubControlMode = useDoraStore.subscribe(
    (s) => s.controlMode,
    (mode, prevMode) => {
      const { phase } = useTrialStore.getState();
      if (phase === "active" && prevMode === "policy" && mode === "teleop") {
        useTrialStore.getState().handleEstop();
      }
    },
  );

  unsubLoadingStage = useDoraStore.subscribe(
    (s) => s.loadingStage,
    (stage) => {
      const { phase } = useTrialStore.getState();
      if (phase === "active" && stage === "error") {
        const errorMsg = useDoraStore.getState().inferenceError ?? "Inference error";
        useTrialStore.getState().handlePolicyError(errorMsg);
      }
    },
  );
}

/**
 * Hook that pairs `initTrialSubscriptions()` with cleanup in a `useEffect`.
 * Use in the trial-view component instead of calling `initTrialSubscriptions()` directly.
 */
export function useTrialSubscriptions(): void {
  useEffect(() => {
    useTrialStore.getState().initFromTaskContext();
    initTrialSubscriptions();
    return () => {
      useTrialStore.getState().cleanup();
    };
  }, []);
}
