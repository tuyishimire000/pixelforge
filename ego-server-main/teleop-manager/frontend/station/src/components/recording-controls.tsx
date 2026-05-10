/**
 * Recording controls panel with start/stop/discard buttons, parameter inputs,
 * and live status.
 *
 * Reads recording state, lease, and connection from doraStore using
 * primitive selectors to prevent cross-slice re-renders.
 *
 * States:
 * - idle: Dataset path & task inputs, "Start Recording" button (disabled without lease or connection)
 * - recording: "Stop Recording" + "Discard" buttons, live stats
 * - finalizing: all buttons disabled, spinner + encoding progress bar
 */

import { useDoraStore } from "@/stores/doraStore";
import { useAuthStore } from "@/stores/authStore";
import { useTaskStore } from "@/stores/taskStore";
import { useSessionStore } from "@/stores/sessionStore";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Play, Square, Trash2, Loader2, AlertTriangle } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { cn, sanitizeDatasetName } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Duration formatter
// ---------------------------------------------------------------------------

function formatDuration(secs: number): string {
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

// ---------------------------------------------------------------------------
// State badge configuration
// ---------------------------------------------------------------------------

const STATE_CONFIG: Record<
  string,
  { label: string; className?: string }
> = {
  idle: {
    label: "Idle",
  },
  recording: {
    label: "Recording",
    className: "bg-destructive text-destructive-foreground animate-pulse",
  },
  finalizing: {
    label: "Finalizing",
    className: "bg-warning text-warning-foreground",
  },
  error: {
    label: "Error",
    className: "bg-destructive text-destructive-foreground",
  },
};

// ---------------------------------------------------------------------------
// Arm status during recording
// ---------------------------------------------------------------------------

function ArmStatusDuringRecording() {
  const armHealth = useSessionStore((s) => s.armHealth);
  if (!armHealth) return null;

  const hasDisconnect = !armHealth.all_connected;

  return (
    <div
      className={cn(
        "flex items-center gap-2 rounded-md px-2 py-1.5 text-[11px]",
        hasDisconnect
          ? "bg-red-500/10 border border-red-500/30 text-red-600 dark:text-red-400"
          : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
      )}
    >
      {hasDisconnect && <AlertTriangle className="size-3 shrink-0" />}
      {armHealth.arms.length > 0
        ? armHealth.arms.map((arm) => (
            <span key={arm.name} className="inline-flex items-center gap-1">
              <span className="font-medium">{arm.name}:</span>
              <span
                className={`size-1.5 rounded-full ${arm.leader_connected ? "bg-emerald-500" : "bg-red-500"}`}
              />
              L
              <span
                className={`size-1.5 rounded-full ${arm.follower_connected ? "bg-emerald-500" : "bg-red-500"}`}
              />
              F
            </span>
          ))
        : armHealth.all_connected
          ? "Arms connected"
          : "Arm disconnected — recording paused"}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function RecordingControls() {
  const recordingState = useDoraStore((s) => s.recordingState);
  const isRecording = useDoraStore((s) => s.isRecording);
  const frameCount = useDoraStore((s) => s.frameCount);
  const durationSecs = useDoraStore((s) => s.durationSecs);
  const memoryMb = useDoraStore((s) => s.memoryMb);
  const encodingProgress = useDoraStore((s) => s.encodingProgress);
  const cameraRecordingStats = useDoraStore((s) => s.cameraRecordingStats);
  const leaseHeld = useDoraStore((s) => s.leaseHeld);
  const connectionStatus = useDoraStore((s) => s.connectionStatus);
  const requestStopRecording = useDoraStore((s) => s.requestStopRecording);
  const discardRecording = useDoraStore((s) => s.discardRecording);
  const availableCameras = useDoraStore((s) => s.availableCameras);
  const defaultRecordingPath = useDoraStore((s) => s.defaultRecordingPath);
  const startCurrentRecording = useDoraStore((s) => s.startCurrentRecording);
  const pendingDatasetName = useDoraStore((s) => s.pendingDatasetName);
  const recordingError = useDoraStore((s) => s.recordingError);
  const pendingTaskDescription = useDoraStore((s) => s.pendingTaskDescription);
  const setPendingDatasetName = useDoraStore((s) => s.setPendingDatasetName);
  const setPendingTaskDescription = useDoraStore((s) => s.setPendingTaskDescription);

  // Auth gate -- recording requires active operator login
  const authStatus = useAuthStore((s) => s.auth.status);
  const isAuthed = authStatus === "active";

  // Task context -- when a task is selected, use its values instead of free defaults
  const taskContext = useTaskStore((s) => s.taskContext);
  const hasTask = taskContext !== null;

  const defaultName = hasTask
    ? sanitizeDatasetName(taskContext.dataset_name || taskContext.task_description || "unnamed-task")
    : `free-${new Date().toISOString().slice(0, 10)}`;

  const datasetName = hasTask ? defaultName : (pendingDatasetName ?? defaultName);
  const taskDescription = hasTask ? taskContext.task_description : pendingTaskDescription;

  const isConnected = connectionStatus === "connected";
  const isIdleOrError = recordingState === "idle" || recordingState === "error";
  const canStart = isConnected && leaseHeld && isAuthed && isIdleOrError;
  const isFinalizing = recordingState === "finalizing";
  const stateConfig = STATE_CONFIG[recordingState] ?? STATE_CONFIG.idle;

  const handleStartRecording = () => {
    startCurrentRecording().catch((err) =>
      console.error("Start recording failed:", err)
    );
  };

  return (
    <Card
      className={cn(
        "transition-all duration-300",
        isRecording && "border-destructive/50",
        recordingState === "error" && "border-destructive/50"
      )}
    >
      <CardHeader className="pb-0">
        <div className="flex items-center justify-between">
          <CardTitle className="text-[14px] font-sans font-semibold">Recording</CardTitle>
          <Badge
            variant="inline"
            className={stateConfig.className}
          >
            {stateConfig.label}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="space-y-3">
        {/* Error banner */}
        {recordingState === "error" && recordingError && (
          <Alert variant="error" icon={AlertTriangle}>
            <AlertDescription className="break-words">{recordingError}</AlertDescription>
          </Alert>
        )}

        {/* Control buttons by state */}
        {isIdleOrError && (
          <Button
            variant="highlight"
            className="w-full"
            disabled={!canStart}
            onClick={handleStartRecording}
          >
            <Play className="size-4" />
            {recordingState === "error" ? "Retry Recording" : "Start Recording"}
            <kbd className="ml-auto rounded-lg border border-white/20 bg-white/15 px-1.5 py-0.5 text-[10px] font-mono text-white">
              Space
            </kbd>
          </Button>
        )}

        {/* Recording parameter inputs (only when idle/error) */}
        {isIdleOrError && (
          <div className="space-y-2">
            <div className="space-y-1">
              <label
                htmlFor="dataset-name"
                className="text-[11px] font-medium text-muted-foreground"
              >
                Dataset Name
              </label>
              <input
                id="dataset-name"
                type="text"
                value={datasetName}
                onChange={(e) => setPendingDatasetName(e.target.value)}
                readOnly={hasTask}
                placeholder={defaultName}
                className={cn(
                  "flex h-8 w-full rounded-md border border-input bg-background px-2 py-1 text-[12px] shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring",
                  hasTask && "bg-muted text-muted-foreground cursor-default"
                )}
              />
              {defaultRecordingPath && (
                <p className="text-[10px] text-muted-foreground truncate" title={`${defaultRecordingPath}/${sanitizeDatasetName(datasetName)}`}>
                  {defaultRecordingPath}/{sanitizeDatasetName(datasetName)}
                </p>
              )}
            </div>
            <div className="space-y-1">
              <label
                htmlFor="task-desc"
                className="text-[11px] font-medium text-muted-foreground"
              >
                Task Description
              </label>
              <input
                id="task-desc"
                type="text"
                value={taskDescription}
                onChange={(e) => setPendingTaskDescription(e.target.value)}
                readOnly={hasTask}
                placeholder="default"
                className={cn(
                  "flex h-8 w-full rounded-md border border-input bg-background px-2 py-1 text-[12px] shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring",
                  hasTask && "bg-muted text-muted-foreground cursor-default"
                )}
              />
            </div>
            {availableCameras.length > 0 && (
              <div className="text-[10px] text-muted-foreground">
                Cameras: {availableCameras.join(", ")}
              </div>
            )}
          </div>
        )}

        {recordingState === "recording" && (
          <div className="flex gap-2">
            <Button
              variant="destructive"
              className="flex-1"
              onClick={() => requestStopRecording()}
            >
              <Square className="size-4" />
              Stop
              <kbd className="ml-auto rounded-lg border border-white/20 bg-white/10 px-1.5 py-0.5 text-[10px] font-mono">
                Space
              </kbd>
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={() => discardRecording()}
              title="Discard recording (Esc)"
            >
              <Trash2 className="size-4" />
            </Button>
          </div>
        )}

        {isFinalizing && (
          <Button className="w-full" disabled>
            <Loader2 className="size-4 animate-spin" />
            Finalizing...
          </Button>
        )}

        {/* Arm connection status during recording */}
        {isRecording && <ArmStatusDuringRecording />}

        {/* Live status (when recording or finalizing) */}
        {(isRecording || isFinalizing) && (
          <div className="space-y-2 text-[12px]">
            <div className="flex justify-between">
              <span className="text-muted-foreground">Frames</span>
              <span className="font-mono">{frameCount.toLocaleString()}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">Duration</span>
              <span className="font-mono">{formatDuration(durationSecs)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">Memory</span>
              <span
                className={cn(
                  "font-mono",
                  memoryMb > 500 && "text-warning"
                )}
              >
                {memoryMb.toFixed(1)} MB
              </span>
            </div>

            {/* Encoding progress bar */}
            {encodingProgress !== null && (
              <div className="space-y-1">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Encoding</span>
                  <span className="font-mono">
                    {Math.round(encodingProgress * 100)}%
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full bg-highlight transition-all duration-300"
                    style={{ width: `${Math.round(encodingProgress * 100)}%` }}
                  />
                </div>
              </div>
            )}

            {/* Per-camera encoder stats */}
            {cameraRecordingStats.length > 0 && (
              <div className="space-y-1.5 pt-1 border-t border-border/50">
                <span className="text-[10px] text-muted-foreground/60 uppercase tracking-wide">
                  Per-Camera
                </span>
                {cameraRecordingStats.map((cam) => {
                  const hasDrops = cam.frames_dropped > 0;
                  const queueHigh = cam.queue_depth > 256;
                  return (
                    <div key={cam.name} className="flex items-center justify-between gap-2">
                      <span className="text-muted-foreground truncate min-w-0">
                        {cam.name}
                      </span>
                      <div className="flex items-center gap-2 shrink-0">
                        {hasDrops && (
                          <span className="text-destructive font-mono">
                            -{cam.frames_dropped}
                          </span>
                        )}
                        {queueHigh && (
                          <span className={cn(
                            "font-mono",
                            cam.queue_depth > 400 ? "text-destructive" : "text-warning",
                          )}>
                            q{cam.queue_depth}
                          </span>
                        )}
                        {!hasDrops && !queueHigh && (
                          <span className="text-emerald-500 font-mono">ok</span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* Disabled state hint */}
        {isIdleOrError && !canStart && isConnected && !leaseHeld && (
          <p className="text-[10px] text-muted-foreground text-center">
            Acquire lease to record
          </p>
        )}
        {isIdleOrError && !isConnected && (
          <p className="text-[10px] text-muted-foreground text-center">
            Connect to Dora to record
          </p>
        )}
        {isIdleOrError && isConnected && leaseHeld && !isAuthed && (
          <p className="text-[10px] text-muted-foreground text-center">
            Login required to record
          </p>
        )}
      </CardContent>
    </Card>
  );
}
