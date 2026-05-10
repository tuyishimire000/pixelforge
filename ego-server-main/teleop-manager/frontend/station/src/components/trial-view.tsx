/**
 * Full-screen trial view for model_eval tasks.
 *
 * Replaces TaskRecordingView when taskContext.task_type === "model_eval".
 * Handles all trial phases (idle, active, scoring) with:
 *   - Amber ring/tint + animated bar during active trial
 *   - Countdown timer overlay when timeout is configured
 *   - Phase-appropriate sidebar (idle) or 60/40 conditions panel (active+)
 *   - Trial counter (N of M or just N)
 *   - Blocked back navigation during active/scoring
 *
 * Condition-based scoring: operator answers binary/categorical/numeric
 * conditions after trial ends. Result (success/failure) and progress
 * are auto-derived from required conditions — no judgment prompt.
 */

import { useState, useEffect } from "react";
import { useTrialStore, useTrialSubscriptions } from "@/stores/trialStore";
import { useTaskStore } from "@/stores/taskStore";
import { useDoraStore } from "@/stores/doraStore";
import { CameraGrid } from "@/components/camera-grid";
import { CountdownTimer } from "@/components/countdown-timer";
import { InferenceMetricsPanel } from "@/components/inference-metrics-panel";
import { ConditionRow } from "@/components/condition-row";
import { EStopButton } from "@/components/e-stop-button";
import { ServiceStatusIndicator } from "@/components/service-status-indicator";
import { PendingSyncsBadge } from "@/components/pending-syncs-badge";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { ArrowLeft, Loader2, Play, Square, CheckCircle, XCircle } from "lucide-react";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Duration formatter
// ---------------------------------------------------------------------------

function formatTrialDuration(ms: number): string {
  const totalSecs = Math.floor(ms / 1000);
  const m = Math.floor(totalSecs / 60);
  const s = totalSecs % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

// ---------------------------------------------------------------------------
// Termination badge
// ---------------------------------------------------------------------------

function TerminationBadge({
  reason,
  errorMessage,
}: {
  reason: string | null;
  errorMessage: string | null;
}) {
  switch (reason) {
    case "timeout":
      return (
        <Badge variant="chip" className="text-yellow-500">
          Timed out
        </Badge>
      );
    case "estop":
      return (
        <Badge variant="chip" className="text-orange-500">
          Ended by E-stop
        </Badge>
      );
    case "policy_error":
      return (
        <span className="text-destructive text-sm">
          Policy error: {errorMessage || "Unknown error"}
        </span>
      );
    case "operator":
      return (
        <Badge variant="chip">
          Ended by operator
        </Badge>
      );
    default:
      return null;
  }
}

// ---------------------------------------------------------------------------
// Sidebar sub-component (idle phase only)
// ---------------------------------------------------------------------------

function IdleSidebar() {
  const startTrial = useTrialStore((s) => s.startTrial);
  const connectionStatus = useDoraStore((s) => s.connectionStatus);
  const leaseHeld = useDoraStore((s) => s.leaseHeld);
  const modelLoaded = useDoraStore((s) => s.modelLoaded);
  const recordingState = useDoraStore((s) => s.recordingState);
  const taskContext = useTaskStore((s) => s.taskContext);

  const connected = connectionStatus === "connected";
  const hasModelId = !!taskContext?.model_id;
  const canStart = connected && leaseHeld && modelLoaded && hasModelId && recordingState === "idle";

  let hintText: string | null = null;
  if (!connected) {
    hintText = "Connect to Dora to start trial";
  } else if (!leaseHeld) {
    hintText = "Acquire lease to start trial";
  } else if (!hasModelId) {
    hintText = "Task has no model assigned — edit the task to set a model";
  } else if (!modelLoaded) {
    hintText = "Load a model to start trial";
  } else if (recordingState !== "idle") {
    hintText = "Wait for current recording to finish";
  }

  return (
    <>
      <InferenceMetricsPanel />
      <Button
        variant="highlight"
        className="w-full"
        disabled={!canStart}
        onClick={() => startTrial()}
      >
        <Play className="size-4" />
        Start Trial
      </Button>
      {hintText && (
        <p className="text-[10px] text-muted-foreground text-center">
          {hintText}
        </p>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Progress indicator
// ---------------------------------------------------------------------------

function ProgressIndicator() {
  const stagesPassed = useTrialStore((s) => s.getStagesPassed());
  const stagesTotal = useTrialStore((s) => s.getStagesTotal());
  const derivedResult = useTrialStore((s) => s.getDerivedResult());

  if (stagesTotal === 0) return null;

  const pct = stagesTotal > 0 ? (stagesPassed / stagesTotal) * 100 : 0;

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        {derivedResult === "success" && (
          <>
            <CheckCircle className="size-5 text-emerald-500" />
            <span className="text-sm font-medium text-emerald-600">
              SUCCESS ({stagesPassed}/{stagesTotal} stages)
            </span>
          </>
        )}
        {derivedResult === "failure" && (
          <>
            <XCircle className="size-5 text-destructive" />
            <span className="text-sm font-medium text-destructive">
              FAILURE ({stagesPassed}/{stagesTotal} stages)
            </span>
          </>
        )}
        {derivedResult === null && (
          <span className="text-sm text-muted-foreground">
            {stagesPassed}/{stagesTotal} stages answered
          </span>
        )}
      </div>
      <div className="h-2 rounded-full bg-muted overflow-hidden">
        <div
          className={cn(
            "h-full rounded-full transition-all duration-300",
            derivedResult === "success" ? "bg-emerald-500" : "bg-primary",
          )}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Conditions panel (right 40% during active/scoring)
// ---------------------------------------------------------------------------

function ConditionsPanel({
  notes,
  setNotes,
  isSubmitting,
  onSubmit,
}: {
  notes: string;
  setNotes: React.Dispatch<React.SetStateAction<string>>;
  isSubmitting: boolean;
  onSubmit: () => void;
}) {
  const phase = useTrialStore((s) => s.phase);
  const endTrial = useTrialStore((s) => s.endTrial);
  const startTime = useTrialStore((s) => s.startTime);
  const terminationReason = useTrialStore((s) => s.terminationReason);
  const errorMessage = useTrialStore((s) => s.errorMessage);
  const remainingSecs = useTrialStore((s) => s.remainingSecs);
  const timeoutSecs = useTrialStore((s) => s.timeoutSecs);
  const frameCount = useDoraStore((s) => s.frameCount);
  const durationSecs = useDoraStore((s) => s.durationSecs);
  const evalCriteria = useTrialStore((s) => s.evalCriteria);
  const conditionResponses = useTrialStore((s) => s.conditionResponses);
  const setConditionValue = useTrialStore((s) => s.setConditionValue);
  const allRequiredAnswered = useTrialStore((s) => s.getAllRequiredAnswered());
  const requiredConditions = useTrialStore((s) => s.getRequiredConditions());
  const observationConditions = useTrialStore((s) => s.getObservationConditions());

  const elapsed = startTime ? Date.now() - startTime : 0;
  const canSubmit = allRequiredAnswered && !isSubmitting;

  return (
    <div className="w-[40%] flex-shrink-0 flex flex-col gap-4 overflow-y-auto border-l border-border pl-4">
      {/* Countdown timer — inline in panel during active trial */}
      {phase === "active" && timeoutSecs != null && remainingSecs != null && (
        <CountdownTimer remainingSecs={remainingSecs} totalSecs={timeoutSecs} />
      )}

      {/* Active phase: End Trial button + stats */}
      {phase === "active" && (
        <>
          <Button
            variant="destructive"
            className="w-full"
            onClick={() => endTrial()}
          >
            <Square className="size-4" />
            End Trial
          </Button>
          <div className="space-y-2 text-[12px]">
            <div className="flex justify-between">
              <span className="text-muted-foreground">Duration</span>
              <span className="font-mono">{formatTrialDuration(elapsed)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">Frames</span>
              <span className="font-mono">{frameCount.toLocaleString()}</span>
            </div>
            {durationSecs > 0 && (
              <div className="flex justify-between">
                <span className="text-muted-foreground">Rec. duration</span>
                <span className="font-mono">{durationSecs.toFixed(1)}s</span>
              </div>
            )}
          </div>
        </>
      )}

      {/* Scoring phase: termination badge + conditions */}
      {phase === "scoring" && (
        <>
          <TerminationBadge reason={terminationReason} errorMessage={errorMessage} />

          {/* Progress indicator */}
          <ProgressIndicator />

          {/* Required conditions (sub-task stages) */}
          {requiredConditions.length > 0 && (
            <div className="space-y-4">
              <h2 className="text-sm font-medium text-muted-foreground">Sub-task Stages</h2>
              {requiredConditions.map((cond, idx) => (
                <ConditionRow
                  key={cond.id}
                  condition={cond}
                  value={conditionResponses[cond.id] ?? null}
                  onChange={(v) => setConditionValue(cond.id, v)}
                  stageNumber={idx + 1}
                />
              ))}
            </div>
          )}

          {/* Observation conditions (non-required) */}
          {observationConditions.length > 0 && (
            <div className="border-t pt-4 space-y-4">
              <h2 className="text-sm font-medium text-muted-foreground">Observations</h2>
              {observationConditions.map((cond) => (
                <ConditionRow
                  key={cond.id}
                  condition={cond}
                  value={conditionResponses[cond.id] ?? null}
                  onChange={(v) => setConditionValue(cond.id, v)}
                />
              ))}
            </div>
          )}

          {/* Notes */}
          <div>
            <label className="text-sm font-medium mb-2 block">
              {evalCriteria?.notes_prompt || "Notes"}
            </label>
            <textarea
              className="w-full h-24 rounded-md border border-input bg-background px-3 py-2 text-sm resize-none focus:outline-none focus:ring-2 focus:ring-ring"
              placeholder="Optional observations about this trial..."
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </div>

          {/* Submit */}
          <div>
            <Button
              variant="highlight"
              className="w-full"
              disabled={!canSubmit}
              onClick={onSubmit}
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="size-4 animate-spin" />
                  Submitting...
                </>
              ) : (
                "Submit & Next Trial"
              )}
            </Button>
            {!allRequiredAnswered && (
              <p className="text-[10px] text-muted-foreground text-center mt-2">
                Answer all required conditions to continue
              </p>
            )}
          </div>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function TrialView() {
  const taskContext = useTaskStore((s) => s.taskContext);
  const clearSelection = useTaskStore((s) => s.clearSelection);

  const phase = useTrialStore((s) => s.phase);
  const trialIndex = useTrialStore((s) => s.trialIndex);

  const showConditionsPanel = phase !== "idle";

  const [notes, setNotes] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Reset form state when phase returns to idle
  useEffect(() => {
    if (phase === "idle") {
      setNotes("");
      setIsSubmitting(false);
    }
  }, [phase]);

  // Initialize trial store and cross-store subscriptions (with cleanup)
  useTrialSubscriptions();

  const handleSubmit = async () => {
    setIsSubmitting(true);
    try {
      await useTrialStore.getState().submitConditions(notes);
    } finally {
      setIsSubmitting(false);
    }
  };

  if (!taskContext) return null;

  const targetTrials = taskContext.target_trials;

  return (
    <div className="flex flex-col h-screen relative transition-all duration-300">
      {/* Top bar */}
      <header className="sticky top-0 z-40 flex items-center gap-4 border-b border-border px-6 py-3 backdrop-blur-[var(--glass-blur)] bg-card">
        {phase === "idle" && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => clearSelection()}
            className="gap-1.5"
          >
            <ArrowLeft className="size-4" />
            Back
          </Button>
        )}

        <div className="flex-1 min-w-0">
          <h1 className="font-serif text-lg font-medium tracking-tight truncate">
            {taskContext.task_description}
          </h1>
        </div>

        <div className="text-sm font-medium">
          Trial{" "}
          <span className="font-mono text-highlight">{trialIndex}</span>
          {targetTrials != null && targetTrials > 0 && (
            <>
              {" "}of{" "}
              <span className="font-mono">{targetTrials}</span>
            </>
          )}
        </div>

        <div className="flex items-center gap-2">
          <ServiceStatusIndicator />
          <PendingSyncsBadge />
        </div>
      </header>

      {/* Main content */}
      <div className="flex flex-1 min-h-0 p-4 gap-4">
        <div className={cn("min-w-0 relative", showConditionsPanel ? "w-[60%]" : "flex-1")}>
          <CameraGrid />
        </div>

        {showConditionsPanel ? (
          <ConditionsPanel
            notes={notes}
            setNotes={setNotes}
            isSubmitting={isSubmitting}
            onSubmit={handleSubmit}
          />
        ) : (
          <aside className="w-72 flex-shrink-0 flex flex-col gap-4 overflow-y-auto">
            <IdleSidebar />
          </aside>
        )}
      </div>

      <EStopButton />
    </div>
  );
}
