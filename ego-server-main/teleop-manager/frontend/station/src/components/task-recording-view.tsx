/**
 * Full-screen task recording view -- replaces the home dashboard when
 * a task is selected.
 *
 * Layout:
 *   - Top bar: task name, episode counter, back button
 *   - Left sidebar: SetupInstructions (collapsible)
 *   - Center: CameraGrid (reused)
 *   - Right sidebar: RecordingControls, TeleopToggle, EStopButton
 *
 * Detects recording-to-idle transitions via doraStore and triggers
 * auto-accept (episode is finalized immediately, no review overlay).
 */

import { useEffect, useRef, useState, useCallback } from "react";
import { useDoraStore } from "@/stores/doraStore";
import { useTaskStore } from "@/stores/taskStore";
import { useSessionStore } from "@/stores/sessionStore";
import { TrialView } from "@/components/trial-view";
import { CameraGrid } from "@/components/camera-grid";
import { RecordingControls } from "@/components/recording-controls";
import { TeleopToggle } from "@/components/teleop-toggle";
import { EStopButton } from "@/components/e-stop-button";
import { SetupInstructions } from "@/components/setup-instructions";
import { RobotMonitor } from "@/components/robot-monitor";

import { EpisodeHistory } from "@/components/episode-history";
import { RecordingCountdown } from "@/components/recording-countdown";
import { UploadSummary } from "@/components/upload-summary";
import { SessionBar } from "@/components/session-bar";
import { ServiceStatusIndicator } from "@/components/service-status-indicator";
import { PendingSyncsBadge } from "@/components/pending-syncs-badge";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { ArrowLeft, Play, CheckCircle, RotateCcw, Timer, AlertTriangle, Activity, Thermometer } from "lucide-react";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Compact motor health status button
// ---------------------------------------------------------------------------

const TEMP_WARNING = 55;
const TEMP_CRITICAL = 70;

function MotorHealthButton({ onClick }: { onClick: () => void }) {
  const motorHealth = useDoraStore((s) => s.motorHealth);
  const thermalShutdown = useDoraStore((s) => s.thermalShutdown);
  const connectionStatus = useDoraStore((s) => s.connectionStatus);

  if (connectionStatus !== "connected") return null;

  const entries = Object.values(motorHealth);
  if (entries.length === 0) return null;

  // Derive overall status from all arms
  let maxTemp = 0;
  let hasError = false;
  let hasClog = false;
  for (const health of entries) {
    if (health.max_temp != null && health.max_temp > maxTemp) maxTemp = health.max_temp;
    if (health.error_codes?.some((c: number) => c !== 0 && c !== 1)) hasError = true;
    if (health.gripper_clogged) hasClog = true;
  }

  const isCritical = thermalShutdown || maxTemp >= TEMP_CRITICAL || hasError;
  const isWarning = maxTemp >= TEMP_WARNING || hasClog;

  const dotColor = isCritical
    ? "bg-red-500"
    : isWarning
      ? "bg-yellow-500"
      : "bg-emerald-500";

  const label = isCritical
    ? "Critical"
    : isWarning
      ? `${Math.round(maxTemp)}°C`
      : "Nominal";

  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex items-center gap-2 rounded-lg border px-3 py-2 transition-colors w-full",
        thermalShutdown
          ? "border-red-500/30 bg-red-500/10 hover:bg-red-500/15"
          : "border-border bg-card/50 hover:bg-accent/40",
      )}
    >
      {thermalShutdown ? (
        <Thermometer className="size-3.5 text-red-500 shrink-0" />
      ) : (
        <Activity className="size-3.5 text-muted-foreground shrink-0" />
      )}
      <span className={cn("text-xs font-medium flex-1 text-left", thermalShutdown && "text-red-500")}>
        {thermalShutdown ? "Cooling down" : "Motors"}
      </span>
      <div className="flex items-center gap-1.5">
        <span className={cn(
          "text-[11px] font-mono",
          thermalShutdown ? "text-red-500" : "text-muted-foreground",
        )}>
          {label}
        </span>
        <div className={cn("size-2 rounded-full", dotColor, thermalShutdown && "animate-pulse")} />
      </div>
    </button>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function TaskRecordingView() {
  const taskContext = useTaskStore((s) => s.taskContext);
  const selectedCollection = useTaskStore((s) => s.selectedCollection);
  const currentEpisodeIndex = useTaskStore((s) => s.currentEpisodeIndex);
  const episodes = useTaskStore((s) => s.episodes);
  const clearSelection = useTaskStore((s) => s.clearSelection);
  const startTaskRecording = useTaskStore((s) => s.startTaskRecording);
  const completeEpisode = useTaskStore((s) => s.completeEpisode);
  const completeCurrentCollection = useTaskStore((s) => s.completeCurrentCollection);
  const resumeCurrentCollection = useTaskStore((s) => s.resumeCurrentCollection);

  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const navigate = useSessionStore((s) => s.navigate);

  const recordingState = useDoraStore((s) => s.recordingState);
  const recordingError = useDoraStore((s) => s.recordingError);
  const frameCount = useDoraStore((s) => s.frameCount);
  const durationSecs = useDoraStore((s) => s.durationSecs);
  const datasetPath = useDoraStore((s) => s.datasetPath);
  const recorderEpisodeIndex = useDoraStore((s) => s.episodeIndex);
  const leaseHeld = useDoraStore((s) => s.leaseHeld);
  const connectionStatus = useDoraStore((s) => s.connectionStatus);
  const shortEpisodeConfirmPending = useDoraStore((s) => s._shortEpisodeConfirmPending);
  const confirmStopRecording = useDoraStore((s) => s.confirmStopRecording);
  const cancelStopConfirm = useDoraStore((s) => s.cancelStopConfirm);
  const discardRecording = useDoraStore((s) => s.discardRecording);

  // Track previous recording state to detect recording -> idle transition
  const prevRecordingState = useRef(recordingState);

  // Capture the "last known good" recording values while actively recording
  // or finalizing. When the backend transitions to "idle", the same status
  // broadcast that sets recordingState="idle" also zeroes frameCount and
  // durationSecs. By the time React re-renders and the useEffect fires,
  // the store values are already 0. This ref preserves the real values
  // from the last "recording" or "finalizing" status update.
  const lastRecordingSnapshot = useRef({
    frameCount: 0,
    durationSecs: 0,
    datasetPath: "",
    episodeIndex: 0,
  });

  // Update the snapshot whenever we have non-zero recording data
  if (
    (recordingState === "recording" || recordingState === "finalizing") &&
    (frameCount > 0 || durationSecs > 0)
  ) {
    lastRecordingSnapshot.current = { frameCount, durationSecs, datasetPath, episodeIndex: recorderEpisodeIndex };
  }

  useEffect(() => {
    const prev = prevRecordingState.current;
    prevRecordingState.current = recordingState;

    // Detect transition from recording/finalizing to idle (episode complete)
    if ((prev === "recording" || prev === "finalizing") && recordingState === "idle" && taskContext) {
      // Skip episode finalization if the recording was discarded — the user
      // pressed Escape to throw away this episode, not save it.
      if (useDoraStore.getState()._discardRequested) {
        useDoraStore.setState({ _discardRequested: false });
        console.info("[TaskRecordingView] Recording discarded, skipping episode finalization");
        lastRecordingSnapshot.current = { frameCount: 0, durationSecs: 0, datasetPath: "", episodeIndex: 0 };
        return;
      }

      // Skip episode finalization if the recorder reported an error — the data
      // files were not written (or are incomplete). Incrementing counts here
      // would create a phantom episode.
      if (recordingError) {
        console.error("[TaskRecordingView] Recording failed, skipping episode finalization:", recordingError);
        lastRecordingSnapshot.current = { frameCount: 0, durationSecs: 0, datasetPath: "", episodeIndex: 0 };
        return;
      }

      // Use the store values if they're non-zero (backend fix sends real data
      // in the idle broadcast), otherwise fall back to the captured snapshot.
      const snap = lastRecordingSnapshot.current;
      const finalFrameCount = frameCount > 0 ? frameCount : snap.frameCount;
      const finalDurationSecs = durationSecs > 0 ? durationSecs : snap.durationSecs;
      const finalDatasetPath = datasetPath || snap.datasetPath;
      // Use the recorder's episode index (auto-detected from disk) rather
      // than the frontend's counter.  The recorder is the source of truth
      // for which episode number was actually written.
      const finalEpisodeIndex = recorderEpisodeIndex > 0 ? recorderEpisodeIndex : snap.episodeIndex;

      completeEpisode({
        episodeIndex: finalEpisodeIndex,
        durationSecs: finalDurationSecs,
        frameCount: finalFrameCount,
        datasetPath: finalDatasetPath,
      });

      // Reset snapshot for next episode
      lastRecordingSnapshot.current = { frameCount: 0, durationSecs: 0, datasetPath: "", episodeIndex: 0 };
    }
  }, [
    recordingState,
    recordingError,
    taskContext,
    currentEpisodeIndex,
    durationSecs,
    frameCount,
    datasetPath,
    recorderEpisodeIndex,
    completeEpisode,
  ]);

  // Countdown state — must be declared before any early returns (Rules of Hooks)
  const [countdownEnabled, setCountdownEnabled] = useState(true);
  const [showCountdown, setShowCountdown] = useState(false);
  const [motorModalOpen, setMotorModalOpen] = useState(false);

  const handleStartRecording = useCallback(() => {
    if (countdownEnabled) {
      setShowCountdown(true);
    } else {
      startTaskRecording();
    }
  }, [countdownEnabled, startTaskRecording]);

  const handleCountdownComplete = useCallback(() => {
    setShowCountdown(false);
    startTaskRecording();
  }, [startTaskRecording]);

  if (!taskContext) return null;

  // Route model_eval tasks to the dedicated TrialView
  if (taskContext.task_type === "model_eval") {
    return <TrialView />;
  }

  const targetEpisodes = taskContext.target_episodes;
  const isConnected = connectionStatus === "connected";
  const canStartRecording =
    isConnected && leaseHeld && recordingState === "idle" && !showCountdown;

  return (
    <div className="flex flex-col h-full relative">
      {/* Top bar */}
      <header className="sticky top-0 z-40 flex items-center gap-4 border-b border-border px-6 py-3 backdrop-blur-[var(--glass-blur)] bg-card">
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            if (sessionStatus === "running") {
              navigate("tasks"); // preserve context, just navigate away
            } else {
              clearSelection(); // full teardown when session idle
            }
          }}
          className="gap-1.5"
        >
          <ArrowLeft className="size-4" />
          Back
        </Button>

        <div className="flex-1 min-w-0">
          <h1 className="font-serif text-lg font-medium tracking-tight truncate">
            {taskContext.task_description}
          </h1>
        </div>

        {/* Session health bar */}
        <SessionBar />

        {/* Countdown toggle */}
        <div className="flex items-center gap-1.5">
          <Timer className={`size-3.5 ${countdownEnabled ? "text-foreground" : "text-muted-foreground"}`} />
          <span className="text-[11px] text-muted-foreground">Countdown</span>
          <Switch
            checked={countdownEnabled}
            onCheckedChange={setCountdownEnabled}
          />
        </div>

        {/* Connectivity indicators */}
        <div className="flex items-center gap-2">
          <ServiceStatusIndicator />
          <PendingSyncsBadge />
        </div>

        {/* Collection lifecycle controls */}
        <div className="flex items-center gap-2">
          {selectedCollection?.status === "in_progress" && recordingState === "idle" && (
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5 text-green-600 border-green-300 hover:bg-green-50 dark:text-green-400 dark:border-green-800 dark:hover:bg-green-950"
              onClick={async () => {
                try {
                  await completeCurrentCollection();
                } catch { /* handled by store */ }
              }}
            >
              <CheckCircle className="size-3.5" />
              Mark Complete
            </Button>
          )}
          {selectedCollection?.status === "completed" && (
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5"
              onClick={async () => {
                try {
                  await resumeCurrentCollection();
                } catch { /* handled by store */ }
              }}
            >
              <RotateCcw className="size-3.5" />
              Continue Collecting
            </Button>
          )}
        </div>

        {/* Episode counter -- prominent */}
        <div className="flex items-center gap-3">
          <div className="text-right">
            <p className="text-sm font-medium leading-none">
              <span className="font-mono text-highlight">
                {selectedCollection?.completed_episodes ?? episodes.length}
              </span>{" "}
              / <span className="font-mono">{targetEpisodes}</span>{" "}
              total
            </p>
            <p className="text-[11px] text-muted-foreground mt-0.5">
              {episodes.length} from this station
            </p>
          </div>
          <Badge
            variant="chip"
            className="font-mono"
          >
            {Math.round(((selectedCollection?.completed_episodes ?? episodes.length) / targetEpisodes) * 100)}%
          </Badge>
        </div>
      </header>

      {/* Main content */}
      <div className="flex flex-1 min-h-0 p-4 gap-4">
        {/* Left sidebar: setup instructions */}
        <aside className="w-72 flex-shrink-0 overflow-y-auto">
          {/* Quick-start button above instructions when idle */}
          {canStartRecording && (
            <Button
              variant="default"
              className="w-full mb-4 bg-highlight text-highlight-foreground hover:bg-highlight/90"
              onClick={handleStartRecording}
            >
              <Play className="size-4" />
              Start Episode {currentEpisodeIndex + 1}
            </Button>
          )}

          <SetupInstructions taskContext={taskContext} />
          <div className="mt-3">
            <MotorHealthButton onClick={() => setMotorModalOpen(true)} />
          </div>
        </aside>

        {/* Center: camera grid + episode history below */}
        <div className="flex-1 min-w-0 flex flex-col gap-4 overflow-y-auto">
          <CameraGrid />

          {/* Episode history for this task */}
          <EpisodeHistory
            mode="task"
            collectionId={taskContext.collection_id}
          />
        </div>

        {/* Right sidebar: controls */}
        <aside className="w-72 flex-shrink-0 flex flex-col gap-4 overflow-y-auto">
          <TeleopToggle />
          <RecordingControls />
          <UploadSummary />
        </aside>
      </div>

      {/* 3-2-1 countdown overlay */}
      {showCountdown && (
        <RecordingCountdown onComplete={handleCountdownComplete} />
      )}

      {/* Emergency stop -- always visible */}
      <EStopButton />

      {/* Motor health modal */}
      <Dialog open={motorModalOpen} onOpenChange={setMotorModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Activity className="size-4" />
              Motor Health
            </DialogTitle>
          </DialogHeader>
          <RobotMonitor />
        </DialogContent>
      </Dialog>

      {/* Short episode confirmation dialog */}
      <Dialog
        open={shortEpisodeConfirmPending}
        onOpenChange={(open) => { if (!open) cancelStopConfirm(); }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <AlertTriangle className="size-4 text-warning" />
              Short Episode
            </DialogTitle>
            <DialogDescription>
              This episode is under 5 seconds ({Math.floor(durationSecs)}s).
              Short recordings are often accidental. Save it anyway?
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                cancelStopConfirm();
                discardRecording();
              }}
            >
              Discard
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={cancelStopConfirm}
            >
              Keep Recording
            </Button>
            <Button
              variant="destructive"
              size="sm"
              onClick={confirmStopRecording}
            >
              Save Anyway
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

    </div>
  );
}
