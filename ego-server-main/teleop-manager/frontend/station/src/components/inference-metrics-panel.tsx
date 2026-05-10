/**
 * Inference metrics panel -- displays real-time VLA inference performance.
 *
 * Shows loading stages during model initialization, active inference metrics
 * (latency, actions/sec, GPU utilization, VRAM) when a model is running,
 * and error state when model loading fails.
 *
 * When no model is loaded, shows a compact "Load Model" button for testing.
 * Phase 16 will replace this with the full eval trial workflow.
 *
 * Follows the Verlet design system and gpu-info-panel visual pattern:
 * frosted glass card, color-coded bars, compact layout, font-mono for values.
 */

import { useState } from "react";
import { Activity, AlertTriangle, Loader2, Power, PowerOff } from "lucide-react";
import { cn } from "@/lib/utils";
import { useDoraStore } from "@/stores/doraStore";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function getLatencyColor(ms: number): string {
  if (ms > 500) return "text-destructive";
  if (ms > 200) return "text-yellow-500";
  return "text-emerald-500";
}

function getUtilColor(percent: number): string {
  if (percent > 80) return "bg-destructive";
  if (percent > 50) return "bg-yellow-500";
  return "bg-emerald-500";
}

function getModeLabel(mode: string): { label: string; className: string } {
  switch (mode) {
    case "lerobot":
      return { label: "LeRobot", className: "bg-blue-500/15 text-blue-400 border-blue-500/25" };
    case "custom":
      return { label: "Custom", className: "bg-amber-500/15 text-amber-400 border-amber-500/25" };
    case "dummy":
      return { label: "Dummy", className: "bg-muted text-muted-foreground border-border" };
    default:
      return { label: mode || "Unknown", className: "bg-muted text-muted-foreground border-border" };
  }
}

const LOADING_STAGES: Record<string, string> = {
  loading_weights: "Loading weights...",
  loading_model: "Loading model...",
  moving_to_gpu: "Moving to GPU...",
  warming_up: "Warming up...",
};

const STAGE_ORDER = ["loading_weights", "loading_model", "moving_to_gpu", "warming_up"];

function formatMb(mb: number): string {
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)} GB`;
  return `${mb.toLocaleString()} MB`;
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function LoadingView({ stage }: { stage: string }) {
  const stageText = LOADING_STAGES[stage] ?? "Loading...";
  const currentIdx = STAGE_ORDER.indexOf(stage);

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <Loader2 className="size-4 animate-spin text-blue-400" />
        <span className="text-sm text-foreground">{stageText}</span>
      </div>
      {/* Stage progress dots */}
      <div className="flex items-center gap-1.5">
        {STAGE_ORDER.map((s, i) => (
          <div
            key={s}
            className={cn(
              "size-2 rounded-full transition-colors",
              i <= currentIdx ? "bg-blue-400" : "bg-muted",
            )}
          />
        ))}
      </div>
    </div>
  );
}

function ErrorView({ message }: { message: string | null }) {
  return (
    <div className="rounded-md bg-destructive/15 border border-destructive/25 p-3 space-y-1">
      <div className="flex items-center gap-2">
        <AlertTriangle className="size-4 text-destructive" />
        <span className="text-sm font-medium text-destructive">Model load failed</span>
      </div>
      {message && (
        <p className="text-xs text-destructive/80 font-mono break-all">{message}</p>
      )}
    </div>
  );
}

function ActiveView() {
  const inferenceMs = useDoraStore((s) => s.inferenceMs);
  const chunkSize = useDoraStore((s) => s.chunkSize);
  const actionsPerSec = useDoraStore((s) => s.actionsPerSec);
  const inferenceMode = useDoraStore((s) => s.inferenceMode);
  const policyName = useDoraStore((s) => s.policyName);
  const gpuUtilizationPct = useDoraStore((s) => s.gpuUtilizationPct);
  const vramUsedMb = useDoraStore((s) => s.vramUsedMb);
  const vramTotalMb = useDoraStore((s) => s.vramTotalMb);
  const maxClampDeg = useDoraStore((s) => s.maxClampDeg);
  const unloadModel = useDoraStore((s) => s.unloadModel);

  const mode = getModeLabel(inferenceMode);

  return (
    <div className="space-y-2.5">
      {/* Mode badge + policy name + unload button */}
      <div className="flex items-center gap-2">
        <span
          className={cn(
            "inline-flex items-center rounded-md px-1.5 py-0.5 text-[10px] font-semibold border",
            mode.className,
          )}
        >
          {mode.label}
        </span>
        {policyName && (
          <span className="text-xs text-muted-foreground font-mono truncate flex-1" title={policyName}>
            {policyName}
          </span>
        )}
        <button
          onClick={() => unloadModel()}
          className="ml-auto p-1 rounded text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors"
          title="Unload model"
        >
          <PowerOff className="size-3.5" />
        </button>
      </div>

      {/* Metrics grid */}
      <div className="grid grid-cols-3 gap-x-3 gap-y-1.5">
        {/* Inference latency */}
        <div className="space-y-0.5">
          <span className="text-[10px] text-muted-foreground">Latency</span>
          <p className={cn("text-sm font-mono font-medium", getLatencyColor(inferenceMs))}>
            {inferenceMs.toFixed(0)}ms
          </p>
        </div>
        {/* Actions/sec */}
        <div className="space-y-0.5">
          <span className="text-[10px] text-muted-foreground">Actions/s</span>
          <p className="text-sm font-mono font-medium text-foreground">
            {actionsPerSec.toFixed(1)}
          </p>
        </div>
        {/* Chunk size */}
        <div className="space-y-0.5">
          <span className="text-[10px] text-muted-foreground">Chunk</span>
          <p className="text-sm font-mono font-medium text-foreground">
            {chunkSize}
          </p>
        </div>
      </div>

      {/* GPU utilization bar -- only shown when data available */}
      {gpuUtilizationPct != null && (
        <div className="space-y-1">
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-muted-foreground">GPU</span>
            <span className="font-mono text-foreground">{gpuUtilizationPct}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div
              className={cn(
                "h-full rounded-full transition-all duration-500",
                getUtilColor(gpuUtilizationPct),
              )}
              style={{ width: `${Math.min(gpuUtilizationPct, 100)}%` }}
            />
          </div>
        </div>
      )}

      {/* VRAM usage bar -- only shown when data available */}
      {vramUsedMb != null && vramTotalMb != null && vramTotalMb > 0 && (
        <div className="space-y-1">
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-muted-foreground">VRAM</span>
            <span className="font-mono text-foreground">
              {formatMb(vramUsedMb)} / {formatMb(vramTotalMb)}
              {" "}({Math.round((vramUsedMb / vramTotalMb) * 100)}%)
            </span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div
              className={cn(
                "h-full rounded-full transition-all duration-500",
                getUtilColor((vramUsedMb / vramTotalMb) * 100),
              )}
              style={{ width: `${Math.min((vramUsedMb / vramTotalMb) * 100, 100)}%` }}
            />
          </div>
        </div>
      )}

      {/* Clamp warning */}
      {maxClampDeg > 10 && (
        <p className="text-[11px] text-yellow-500 font-mono">
          Clamping: {maxClampDeg.toFixed(1)} deg
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function InferenceMetricsPanel() {
  const loadingStage = useDoraStore((s) => s.loadingStage);
  const modelLoaded = useDoraStore((s) => s.modelLoaded);
  const inferenceError = useDoraStore((s) => s.inferenceError);
  const leaseHeld = useDoraStore((s) => s.leaseHeld);
  const connectionStatus = useDoraStore((s) => s.connectionStatus);
  const loadModel = useDoraStore((s) => s.loadModel);
  const [loadError, setLoadError] = useState<string | null>(null);

  const isLoading =
    loadingStage === "loading_weights" ||
    loadingStage === "loading_model" ||
    loadingStage === "moving_to_gpu" ||
    loadingStage === "warming_up";

  const isError = loadingStage === "error";
  const isReady = loadingStage === "ready" || (modelLoaded && !isLoading && !isError);
  const isUnloaded = loadingStage === "unloaded" && !modelLoaded;
  const connected = connectionStatus === "connected";

  // Always show when connected — unloaded state shows load button
  if (!connected) return null;

  return (
    <div className="backdrop-blur-sm bg-card rounded-lg border border-border p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center gap-2">
        <Activity className="size-4 text-muted-foreground" />
        <span className="text-sm font-medium">Inference</span>
      </div>

      {/* Content based on state */}
      {isError && <ErrorView message={inferenceError} />}
      {isLoading && <LoadingView stage={loadingStage} />}
      {isReady && <ActiveView />}
      {isUnloaded && (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">No model loaded</p>
          <button
            onClick={async () => {
              setLoadError(null);
              try {
                await loadModel("dummy", "cpu");
              } catch (e) {
                setLoadError(e instanceof Error ? e.message : String(e));
              }
            }}
            disabled={!leaseHeld || isLoading}
            className={cn(
              "w-full flex items-center justify-center gap-2 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors",
              leaseHeld
                ? "border-border bg-background text-foreground hover:bg-muted"
                : "border-border/50 bg-muted/50 text-muted-foreground cursor-not-allowed",
            )}
          >
            <Power className="size-3.5" />
            Load Dummy Model
          </button>
          {!leaseHeld && (
            <p className="text-[10px] text-muted-foreground">Acquire lease first</p>
          )}
          {loadError && (
            <p className="text-[10px] text-destructive">{loadError}</p>
          )}
        </div>
      )}
    </div>
  );
}
