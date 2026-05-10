/**
 * Session controls with start/stop buttons and multi-step startup progress.
 *
 * Shows a 4-step vertical stepper during startup:
 *   1. Generating YAML
 *   2. Starting daemon
 *   3. Starting dataflow
 *   4. Ready
 *
 * Steps collapse once complete. After all steps finish, the progress section
 * collapses into a compact "Session Running" green badge after 2 seconds.
 *
 * Includes a "View Dataflow" advanced toggle for reading the generated YAML.
 */

import { useState, useEffect, useRef, useCallback } from "react";
import { useSessionStore } from "@/stores/sessionStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import { useTaskStore } from "@/stores/taskStore";
import { Button } from "@/components/ui/button";
import {
  Play,
  Square,
  Loader2,
  CheckCircle2,
  XCircle,
  ChevronDown,
  ChevronRight,
  Code2,
} from "lucide-react";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";

// ---------------------------------------------------------------------------
// Startup step definitions
// ---------------------------------------------------------------------------

const STARTUP_STEPS = [
  { key: "generating_yaml", label: "Generating YAML" },
  { key: "starting_daemon", label: "Starting daemon" },
  { key: "starting_dataflow", label: "Starting dataflow" },
  { key: "initializing_arms", label: "Initializing arms" },
  { key: "initializing_cameras", label: "Initializing cameras" },
  { key: "connecting", label: "Connecting to dataflow" },
  { key: "ready", label: "Ready" },
] as const;

// ---------------------------------------------------------------------------
// Startup progress stepper
// ---------------------------------------------------------------------------

function StartupStepper() {
  const startupProgress = useSessionStore((s) => s.startupProgress);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const [collapsed, setCollapsed] = useState(false);

  // Find the progress entry for a step key
  const getStepProgress = (key: string) =>
    startupProgress.find((p) => p.step === key);

  // Find the first failed step
  const failedStep = startupProgress.find((p) => p.status === "failed");

  // Auto-collapse 2 seconds after session becomes "running"
  useEffect(() => {
    if (sessionStatus === "running") {
      const timer = setTimeout(() => setCollapsed(true), 2000);
      return () => clearTimeout(timer);
    }
    setCollapsed(false);
  }, [sessionStatus]);

  // Collapsed state: compact running badge
  if (collapsed && sessionStatus === "running") {
    return (
      <button
        type="button"
        onClick={() => setCollapsed(false)}
        className="inline-flex items-center gap-2 rounded-full bg-emerald-500/10 border border-emerald-500/30 px-3 py-1.5 text-sm font-medium text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/20 transition-colors"
      >
        <CheckCircle2 className="size-4" />
        Session Running
        <ChevronDown className="size-3" />
      </button>
    );
  }

  return (
    <div className="space-y-1">
      {STARTUP_STEPS.map((step) => {
        const progress = getStepProgress(step.key);
        const isComplete = progress?.status === "complete";
        const isInProgress = progress?.status === "in_progress";
        const isFailed = progress?.status === "failed";
        const isNotStarted = !progress;

        return (
          <div
            key={step.key}
            className={`flex items-start gap-3 px-3 py-1.5 rounded-md transition-all ${
              isComplete ? "opacity-60" : ""
            }`}
          >
            {/* Status indicator */}
            <div className="mt-0.5 shrink-0">
              {isInProgress && (
                <Loader2 className="size-4 text-blue-500 animate-spin" />
              )}
              {isComplete && (
                <CheckCircle2 className="size-4 text-emerald-500" />
              )}
              {isFailed && <XCircle className="size-4 text-destructive" />}
              {isNotStarted && (
                <div className="size-4 rounded-full border-2 border-border" />
              )}
            </div>

            {/* Step content */}
            <div className="flex-1 min-w-0">
              <span
                className={`text-sm ${
                  isInProgress
                    ? "font-medium text-foreground"
                    : isComplete
                      ? "text-muted-foreground"
                      : isFailed
                        ? "text-destructive font-medium"
                        : "text-muted-foreground"
                }`}
              >
                {step.label}
              </span>

              {/* Step message */}
              {isInProgress && progress?.message && (
                <p className="text-[11px] text-muted-foreground mt-0.5">
                  {progress.message}
                </p>
              )}
            </div>
          </div>
        );
      })}

      {/* Error display for failed step */}
      {failedStep && (
        <Alert variant="error" className="mt-2">
          <AlertTitle>Failed at: {failedStep.step.replace(/_/g, " ")}</AlertTitle>
          {failedStep.error && (
            <AlertDescription className="font-mono whitespace-pre-wrap break-all">
              {failedStep.error}
            </AlertDescription>
          )}
        </Alert>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// YAML viewer toggle
// ---------------------------------------------------------------------------

function YamlViewer() {
  const [expanded, setExpanded] = useState(false);
  const sessionYaml = useSessionStore((s) => s.sessionYaml);
  const fetchSessionYaml = useSessionStore((s) => s.fetchSessionYaml);

  const handleToggle = async () => {
    if (!expanded && !sessionYaml) {
      await fetchSessionYaml();
    }
    setExpanded(!expanded);
  };

  return (
    <div className="mt-3">
      <button
        type="button"
        onClick={handleToggle}
        className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
      >
        <Code2 className="size-3" />
        {expanded ? <ChevronDown className="size-3" /> : <ChevronRight className="size-3" />}
        View Dataflow
      </button>

      {expanded && (
        <div className="mt-2 rounded-lg border border-border bg-black/30 overflow-auto max-h-80">
          <pre className="p-3 text-[11px] font-mono text-muted-foreground leading-relaxed whitespace-pre">
            {sessionYaml ?? "No YAML generated yet."}
          </pre>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function SessionControls() {
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const preflightPassing = useSessionStore((s) => s.preflightPassing);
  const crashError = useSessionStore((s) => s.crashError);
  const startSession = useSessionStore((s) => s.startSession);
  const stopSession = useSessionStore((s) => s.stopSession);
  const runPreflightChecks = useSessionStore((s) => s.runPreflightChecks);

  // Track hardware/task changes to re-trigger preflight checks
  const hwProfile = useHardwareStore((s) => s.profile);
  const selectedCollection = useTaskStore((s) => s.selectedCollection);

  const isRunning_ = useRef(false);
  const runChecks = useCallback(async () => {
    if (isRunning_.current) return;
    isRunning_.current = true;
    try {
      await runPreflightChecks();
    } finally {
      isRunning_.current = false;
    }
  }, [runPreflightChecks]);

  // Poll preflight checks every 5s while idle
  useEffect(() => {
    runChecks();
    const id = setInterval(runChecks, 5_000);
    return () => clearInterval(id);
  }, [runChecks]);

  // Re-run when hardware profile or selected task changes
  useEffect(() => {
    runChecks();
  }, [hwProfile, selectedCollection, runChecks]);

  const isIdle = sessionStatus === "idle";
  const isStarting = sessionStatus === "starting";
  const isRunning = sessionStatus === "running";
  const isStopping = sessionStatus === "stopping";
  const isCrashed = sessionStatus === "crashed";

  const canStart = (isIdle || isCrashed) && preflightPassing;
  const showProgress = isStarting || isRunning;
  const showStop = isRunning || isStarting;

  // Start handler: re-run preflight checks first
  const handleStart = async () => {
    await runPreflightChecks();
    // Re-check after async preflight -- read latest state directly
    const { preflightPassing: passing } = useSessionStore.getState();
    if (passing) {
      await startSession();
    }
  };

  // Button text based on status
  const getStartButtonText = () => {
    if (isStarting) return "Starting...";
    if (isRunning) return "Session Running";
    if (isStopping) return "Stopping...";
    if (isCrashed) return "Start Session";
    return "Start Session";
  };

  return (
    <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-4">
      {/* Header */}
      <div className="flex items-center gap-2">
        <span className="text-sm font-medium">Session Controls</span>
      </div>

      {/* Start / Stop buttons */}
      <div className="flex items-center gap-3">
        <Button
          variant="highlight"
          size="lg"
          onClick={handleStart}
          disabled={!canStart}
          className="flex-1"
        >
          {isStarting ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <Play className="size-4" />
          )}
          {getStartButtonText()}
        </Button>

        {showStop && (
          <Button
            variant="outline"
            size="lg"
            onClick={stopSession}
            disabled={isStopping}
          >
            <Square className="size-4" />
            Stop Session
          </Button>
        )}
      </div>

      {/* Crash error display */}
      {isCrashed && crashError && (
        <Alert variant="error">
          <AlertTitle>Session Crashed</AlertTitle>
          <AlertDescription className="font-mono whitespace-pre-wrap break-all">
            {crashError}
          </AlertDescription>
        </Alert>
      )}

      {/* Startup progress stepper */}
      {showProgress && <StartupStepper />}

      {/* YAML viewer (advanced) */}
      <YamlViewer />
    </div>
  );
}
