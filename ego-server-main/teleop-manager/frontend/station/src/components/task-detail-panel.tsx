/**
 * Task detail panel — full task information for the Tasks page.
 *
 * Shows task description, setup instructions, hardware requirements,
 * compatibility status, camera preview (V4L2 or Dora), session controls,
 * and context-sensitive action buttons. The session can only be started
 * from here — not from the dashboard.
 */

import { useState, useMemo, useCallback } from "react";
import { useTaskStore } from "@/stores/taskStore";
import { useSessionStore } from "@/stores/sessionStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import { computeHardwareChecks, isHardwareReady } from "@/lib/hardware-checks";
import type { CheckSeverity } from "@/lib/hardware-checks";
import { useDoraStore } from "@/stores/doraStore";
import { getActiveCameraRoles, cameraRoleDisplayName, commands } from "@/lib/tauri";
import { cn } from "@/lib/utils";
import { CameraPreviewThumbnail } from "@/components/camera-preview-thumbnail";
import { CameraFeed } from "@/components/camera-feed";
import { SessionCard } from "@/components/session-card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { EpisodeHistory } from "@/components/episode-history";
import { RobotMonitor } from "@/components/robot-monitor";
import {
  Play,
  ArrowRight,
  Rocket,
  ListOrdered,
  StickyNote,
  Box,
  Camera,
  Cpu,
  Video,
  Eye,
  Film,
  RefreshCw,
  AlertTriangle,
  Zap,
  Loader2,
} from "lucide-react";
import type { TaskResponse, CollectionResponse } from "@/lib/tauri";

// ---------------------------------------------------------------------------
// Camera preview section (V4L2 when idle, Dora when session running)
// ---------------------------------------------------------------------------

interface RobotConfig {
  robot_type?: string;
  arm_platform?: string;
  camera_preset?: string;
  cameras?: { name: string }[];
  arm_dof?: number;
}

function CameraPreviewSection({ task }: { task: TaskResponse }) {
  const profile = useHardwareStore((s) => s.profile);
  const scan = useHardwareStore((s) => s.scan);
  const scanning = useHardwareStore((s) => s.scanning);
  const setCameraAssignment = useHardwareStore((s) => s.setCameraAssignment);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const isRunning = sessionStatus === "running";

  // Bumping previewKey remounts all CameraPreviewThumbnails, restarting V4L2.
  const [previewKey, setPreviewKey] = useState(0);
  const [retrying, setRetrying] = useState(false);

  const handleRetry = useCallback(async () => {
    setRetrying(true);
    try {
      // Refresh hardware state (CAN interfaces, device path checks)
      const freshProfile = await commands.refreshHardwareState();
      useHardwareStore.setState({ profile: freshProfile });
    } catch { /* best-effort */ }
    // Force all camera previews to restart by remounting
    setPreviewKey((k) => k + 1);
    setRetrying(false);
  }, []);

  const config = task.robot_config as RobotConfig | undefined;
  const taskCameraNames = config?.cameras?.map((c) => c.name) ?? null;

  const cameraRoles = useMemo(
    () => getActiveCameraRoles(profile?.inferred_robot_type ?? null, taskCameraNames),
    [profile?.inferred_robot_type, taskCameraNames],
  );

  const cameras = profile?.cameras ?? [];
  const assignments = profile?.camera_assignments ?? {};

  // Reverse map: device_id -> role
  const deviceToRole = useMemo(() => {
    const map: Record<string, string> = {};
    for (const [role, deviceId] of Object.entries(assignments)) {
      if (cameraRoles.includes(role)) {
        map[deviceId] = role;
      }
    }
    return map;
  }, [assignments, cameraRoles]);

  // Set of roles already assigned (for disabling in other dropdowns)
  const assignedRoles = useMemo(
    () => new Set(Object.values(deviceToRole)),
    [deviceToRole],
  );

  // Unassigned required roles
  const unassignedRoles = useMemo(
    () => cameraRoles.filter((role) => !assignedRoles.has(role)),
    [cameraRoles, assignedRoles],
  );

  const handleRoleChange = async (deviceId: string, value: string) => {
    await setCameraAssignment(deviceId, value === "__none__" ? null : value);
  };

  const gridCols =
    cameras.length <= 1
      ? "grid-cols-1"
      : cameras.length <= 4
        ? "grid-cols-2"
        : "grid-cols-3";

  if (cameras.length === 0) {
    return (
      <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-dashed border-border p-6 text-center">
        <Camera className="size-8 text-muted-foreground/30 mx-auto mb-2" />
        <p className="text-xs text-muted-foreground mb-3">
          No cameras detected. Connect cameras and rescan.
        </p>
        <div className="flex items-center justify-center gap-2">
          <Button variant="outline" size="sm" onClick={handleRetry} disabled={retrying}>
            <RefreshCw className={`size-3.5 ${retrying ? "animate-spin" : ""}`} />
            Retry
          </Button>
          <Button variant="outline" size="sm" onClick={() => scan()} disabled={scanning}>
            <RefreshCw className={`size-3.5 ${scanning ? "animate-spin" : ""}`} />
            Rescan
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {/* Camera controls */}
      {!isRunning && (
        <div className="flex items-center justify-end gap-1.5">
          <button
            type="button"
            onClick={handleRetry}
            disabled={retrying}
            className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`size-3 ${retrying ? "animate-spin" : ""}`} />
            Retry
          </button>
          <button
            type="button"
            onClick={() => scan()}
            disabled={scanning}
            className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`size-3 ${scanning ? "animate-spin" : ""}`} />
            Rescan
          </button>
        </div>
      )}
      <div className={`grid ${gridCols} gap-3`}>
        {cameras.map((cam) => {
          const role = deviceToRole[cam.device_id] ?? null;
          const showDoraFeed = isRunning && role;

          return (
            <div key={`${cam.device_id}-${previewKey}`} className="space-y-1.5">
              <p className="text-[11px] font-medium text-muted-foreground truncate" title={cam.device_path}>
                {cam.name} <span className="text-muted-foreground/50">· {cam.device_path}</span>
              </p>
              {showDoraFeed ? (
                <CameraFeed cameraId={role} />
              ) : (
                <CameraPreviewThumbnail devicePath={cam.grab_test_passed ? cam.device_path : null} role={role ?? cam.device_id} />
              )}
              <Select
                value={role ?? "__none__"}
                onValueChange={(v) => {
                  void handleRoleChange(cam.device_id, v);
                }}
                disabled={isRunning}
              >
                <SelectTrigger className="h-7 text-[11px] w-full">
                  <SelectValue placeholder="Assign role..." />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__none__" className="text-[11px]">
                    <span className="text-muted-foreground">-- None --</span>
                  </SelectItem>
                  {cameraRoles.map((r) => {
                    const isUsedElsewhere = assignedRoles.has(r) && r !== role;
                    return (
                      <SelectItem
                        key={r}
                        value={r}
                        disabled={isUsedElsewhere}
                        className="text-[11px]"
                      >
                        {cameraRoleDisplayName(r)}
                        {isUsedElsewhere ? " (assigned)" : ""}
                      </SelectItem>
                    );
                  })}
                </SelectContent>
              </Select>
            </div>
          );
        })}
      </div>

      {/* Unassigned roles warning */}
      {unassignedRoles.length > 0 && !isRunning && (
        <div className="flex items-start gap-1.5 text-[11px] text-amber-500">
          <AlertTriangle className="size-3.5 shrink-0 mt-0.5" />
          <span>
            Unassigned: {unassignedRoles.map((r) => cameraRoleDisplayName(r)).join(", ")}
          </span>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Hardware checklist (task-specific pre-flight checks)
// ---------------------------------------------------------------------------

function SeverityDot({ severity }: { severity: CheckSeverity }) {
  return (
    <div className={cn(
      "size-1.5 rounded-full shrink-0",
      severity === "ok" && "bg-emerald-500",
      severity === "warning" && "bg-yellow-500",
      severity === "error" && "bg-red-500",
    )} />
  );
}

function HardwareChecklist({ task }: { task: TaskResponse }) {
  const profile = useHardwareStore((s) => s.profile);
  const scan = useHardwareStore((s) => s.scan);
  const scanning = useHardwareStore((s) => s.scanning);
  const canDiagnostics = useHardwareStore((s) => s.canDiagnostics);
  const diagnoseCan = useHardwareStore((s) => s.diagnoseCan);
  const enableCanBatch = useHardwareStore((s) => s.enableCanBatch);
  const enablingCan = useHardwareStore((s) => s.enablingCan);

  const [checkingAll, setCheckingAll] = useState(false);

  const checks = useMemo(
    () => computeHardwareChecks(profile, task.robot_config, canDiagnostics),
    [profile, task.robot_config, canDiagnostics],
  );

  const lastScan = profile?.last_scan
    ? new Date(profile.last_scan).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : null;

  const canInterfaces = profile?.can_interfaces ?? [];
  const hasDownCan = canInterfaces.some((i) => i.state !== "up");

  async function enableAndCheckCan() {
    setCheckingAll(true);
    try {
      // Bring up any down CAN interfaces first
      if (hasDownCan) {
        await enableCanBatch();
      }
      // Then diagnose all up interfaces to verify robots respond
      const fresh = useHardwareStore.getState().profile;
      const upInterfaces = (fresh?.can_interfaces ?? []).filter((i) => i.state === "up");
      await Promise.all(upInterfaces.map((iface) => diagnoseCan(iface.name)));
    } finally {
      setCheckingAll(false);
    }
  }

  return (
    <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Cpu className="size-3.5 text-muted-foreground" />
          <span className="text-xs font-medium">Pre-flight Checks</span>
          {lastScan && (
            <span className="text-[10px] text-muted-foreground/60">
              scanned {lastScan}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          {canInterfaces.length > 0 && (
            <button
              type="button"
              onClick={enableAndCheckCan}
              disabled={checkingAll || enablingCan !== null}
              className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
            >
              {checkingAll || enablingCan !== null ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <Zap className="size-3" />
              )}
              {hasDownCan ? "Enable & Check" : "Check"}
            </button>
          )}
          <button
            type="button"
            onClick={() => scan()}
            disabled={scanning}
            className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`size-3 ${scanning ? "animate-spin" : ""}`} />
            Rescan
          </button>
        </div>
      </div>

      {/* Check items */}
      <div className="space-y-1">
        {checks.map((check, i) => (
          <div key={i} className="flex items-center gap-2 py-0.5 text-xs">
            <SeverityDot severity={check.severity} />
            <span className="font-medium">{check.label}</span>
            {check.detail && (
              <span className="ml-auto text-muted-foreground text-[11px] truncate max-w-[200px]" title={check.detail}>
                {check.detail}
              </span>
            )}
          </div>
        ))}
      </div>

    </div>
  );
}

// ---------------------------------------------------------------------------
// Task type badge
// ---------------------------------------------------------------------------

function TaskTypeBadge({ type }: { type: string }) {
  const labels: Record<string, string> = {
    data_collection: "Data Collection",
    model_eval: "Model Eval",
    dagger: "DAgger",
    qc_review: "QC Review",
  };
  return (
    <Badge variant="chip" className="text-[10px]">
      {labels[type] ?? type}
    </Badge>
  );
}

// ---------------------------------------------------------------------------
// Progress counter (top-right of header)
// ---------------------------------------------------------------------------

function ProgressCounter({ collection }: { collection: CollectionResponse }) {
  const isEval =
    collection.target_trials != null && collection.target_trials > 0;
  const completed = isEval
    ? (collection.completed_trials ?? 0)
    : collection.completed_episodes;
  const target = isEval
    ? (collection.target_trials ?? 0)
    : collection.target_episodes;
  const pct = target > 0 ? Math.round((completed / target) * 100) : 0;
  const isDone = completed >= target && target > 0;

  return (
    <div className="shrink-0 backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border px-4 py-3 text-center min-w-[100px]">
      <div className="flex items-center justify-center gap-1.5 mb-1">
        <Film className={`size-3.5 ${isDone ? "text-emerald-500" : "text-muted-foreground"}`} />
        <span className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
          {isEval ? "Trials" : "Episodes"}
        </span>
      </div>
      <p className={`text-2xl font-semibold tabular-nums tracking-tight ${isDone ? "text-emerald-500" : "text-foreground"}`}>
        {completed}
        <span className="text-base text-muted-foreground font-normal">/{target}</span>
      </p>
      {target > 0 && (
        <div className="mt-1.5 h-1.5 rounded-full bg-secondary overflow-hidden">
          <div
            className={`h-full rounded-full transition-all ${isDone ? "bg-emerald-500" : "bg-primary"}`}
            style={{ width: `${Math.min(pct, 100)}%` }}
          />
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

interface TaskDetailPanelProps {
  collection: CollectionResponse;
  task: TaskResponse;
}

export function TaskDetailPanel({ collection, task }: TaskDetailPanelProps) {
  const startTaskRecording = useTaskStore((s) => s.startTaskRecording);
  const episodes = useTaskStore((s) => s.episodes);
  const navigate = useSessionStore((s) => s.navigate);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const isRunning = sessionStatus === "running";

  const profile = useHardwareStore((s) => s.profile);
  const scan = useHardwareStore((s) => s.scan);
  const scanning = useHardwareStore((s) => s.scanning);
  const enableCanBatch = useHardwareStore((s) => s.enableCanBatch);
  const diagnoseCan = useHardwareStore((s) => s.diagnoseCan);
  const enablingCan = useHardwareStore((s) => s.enablingCan);
  const canDiagnostics = useHardwareStore((s) => s.canDiagnostics);

  const connectionStatus = useDoraStore((s) => s.connectionStatus);
  const leaseHeld = useDoraStore((s) => s.leaseHeld);
  const recordingState = useDoraStore((s) => s.recordingState);
  const isConnected = connectionStatus === "connected";

  const canRecord =
    isConnected && leaseHeld && recordingState === "idle" && isRunning;

  // Hardware readiness gate — uses the shared check system so the hero
  // button and the HardwareChecklist below it always agree.
  const canInterfaces = profile?.can_interfaces ?? [];
  const hasDownCan = canInterfaces.some((i) => i.state !== "up");

  const hardwareChecks = useMemo(
    () => computeHardwareChecks(profile, task.robot_config, canDiagnostics),
    [profile, task.robot_config, canDiagnostics],
  );
  const canReady = isHardwareReady(hardwareChecks);

  // Hero-button: full scan → enable → diagnose pipeline
  const [checkingHardware, setCheckingHardware] = useState(false);
  const [heroError, setHeroError] = useState<string | null>(null);

  async function heroEnableAndCheck() {
    setCheckingHardware(true);
    setHeroError(null);
    try {
      // 1. Full scan — discovers new CAN interfaces and cameras
      await scan();

      // 2. Enable any down CAN interfaces found by the scan
      const afterScan = useHardwareStore.getState();
      const downAfterScan = (afterScan.profile?.can_interfaces ?? []).some(
        (i) => i.state !== "up",
      );
      if (downAfterScan) {
        await enableCanBatch();
      }

      // 3. Diagnose all up interfaces (motor probe)
      const afterEnable = useHardwareStore.getState().profile;
      const upInterfaces = (afterEnable?.can_interfaces ?? []).filter(
        (i) => i.state === "up",
      );
      await Promise.all(upInterfaces.map((iface) => diagnoseCan(iface.name)));

      // 4. Verify readiness — surface first error if still not ready
      const finalState = useHardwareStore.getState();
      const finalChecks = computeHardwareChecks(
        finalState.profile,
        task.robot_config,
        finalState.canDiagnostics,
      );
      if (!isHardwareReady(finalChecks)) {
        const firstError = finalChecks.find((c) => c.severity === "error");
        setHeroError(firstError?.detail ?? "Hardware check failed. See details below.");
      }
    } catch (err) {
      setHeroError(err instanceof Error ? err.message : String(err));
    } finally {
      setCheckingHardware(false);
    }
  }

  const displayName =
    collection.name ?? collection.dataset_name ?? "Untitled Collection";

  const hasObjects = task.objects_list && task.objects_list.length > 0;
  const hasActions =
    task.expected_action_sequence && task.expected_action_sequence.length > 0;
  const hasNotes = task.setup_notes && task.setup_notes.trim().length > 0;
  const hasDemoVideo = !!task.demo_video_url;

  // Toggle between demo video and live preview when demo video exists
  const [previewTab, setPreviewTab] = useState<"demo" | "live">(
    hasDemoVideo ? "demo" : "live",
  );

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <h2 className="font-serif text-lg font-medium tracking-tight">
              {task.name}
            </h2>
            <TaskTypeBadge type={task.task_type} />
          </div>
          {task.description && task.description !== task.name && (
            <p className="text-sm text-muted-foreground mt-1">
              {task.description}
            </p>
          )}
          <div className="flex items-center gap-3 mt-2 text-xs text-muted-foreground">
            <span>{displayName}</span>
            {collection.due_date && (
              <>
                <span className="text-border">·</span>
                <span>Due {new Date(collection.due_date).toLocaleDateString()}</span>
              </>
            )}
            {task.created_by && (
              <>
                <span className="text-border">·</span>
                <span>Created by {task.created_by}</span>
              </>
            )}
          </div>
        </div>

        {/* Progress counter */}
        <ProgressCounter collection={collection} />
      </div>

      {/* Two-column layout: task info | live controls */}
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_minmax(340px,1fr)] gap-6">
        {/* Left column: task details */}
        <div className="space-y-6 min-w-0">
          {/* Session launch / status — hero button swaps based on hardware readiness */}
          {!isRunning ? (
            canReady ? (
              <Button
                variant="highlight"
                size="lg"
                className="w-full"
                onClick={() => navigate("session-launch")}
              >
                <Rocket className="size-4" />
                Start Session
              </Button>
            ) : (
              <div className="space-y-2">
                <Button
                  variant="default"
                  size="lg"
                  className="w-full"
                  onClick={heroEnableAndCheck}
                  disabled={checkingHardware || scanning || enablingCan !== null}
                >
                  {checkingHardware || scanning || enablingCan !== null ? (
                    <Loader2 className="size-4 animate-spin" />
                  ) : (
                    <Zap className="size-4" />
                  )}
                  {hasDownCan ? "Scan & Enable Hardware" : "Scan & Check Hardware"}
                </Button>
                {heroError && (
                  <Alert variant="error" icon={AlertTriangle}>
                    <AlertDescription>{heroError}</AlertDescription>
                  </Alert>
                )}
              </div>
            )
          ) : (
            <SessionCard />
          )}

          {/* Hardware checklist (always visible) */}
          <HardwareChecklist task={task} />

          {/* Episode history (always visible) */}
          <EpisodeHistory mode="global" />

          {/* Setup instructions */}
          {(hasObjects || hasActions || hasNotes) && (
            <div className="space-y-4">
              {hasObjects && (
                <div>
                  <div className="flex items-center gap-1.5 mb-1.5">
                    <Box className="size-3.5 text-muted-foreground" />
                    <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                      Required Objects
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {task.objects_list!.map((obj, i) => (
                      <span
                        key={i}
                        className="inline-flex items-center rounded-md bg-secondary px-2.5 py-1 text-[12px] text-secondary-foreground"
                      >
                        {obj}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {hasActions && (
                <div>
                  <div className="flex items-center gap-1.5 mb-1.5">
                    <ListOrdered className="size-3.5 text-muted-foreground" />
                    <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                      Expected Steps
                    </p>
                  </div>
                  <ol className="list-decimal list-inside space-y-1 text-[13px]">
                    {task.expected_action_sequence!.map((action, i) => (
                      <li key={i}>{action}</li>
                    ))}
                  </ol>
                </div>
              )}

              {hasNotes && (
                <div>
                  <div className="flex items-center gap-1.5 mb-1.5">
                    <StickyNote className="size-3.5 text-muted-foreground" />
                    <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                      Setup Notes
                    </p>
                  </div>
                  <p className="text-[13px] whitespace-pre-wrap text-muted-foreground">
                    {task.setup_notes}
                  </p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Right column: actions + cameras + episode history */}
        <div className="space-y-6 min-w-0">
          {/* Action buttons */}
          <div className="flex flex-wrap items-center gap-3">
            {canRecord && (
              <Button
                variant="default"
                className="bg-highlight text-highlight-foreground hover:bg-highlight/90"
                onClick={() => {
                  startTaskRecording();
                  navigate("record");
                }}
              >
                <Play className="size-4" />
                Start Episode {episodes.length + 1}
              </Button>
            )}
            {isRunning && (
              <Button variant="outline" onClick={() => navigate("record")}>
                Go to Recording
                <ArrowRight className="size-4" />
              </Button>
            )}
          </div>

          {/* Demo video / Live preview with toggle tabs */}
          <div>
            <div className="flex items-center gap-1.5 mb-2">
              {hasDemoVideo ? (
                <div className="flex items-center gap-1 rounded-md border border-border overflow-hidden text-[11px]">
                  <button
                    type="button"
                    onClick={() => setPreviewTab("demo")}
                    className={`inline-flex items-center gap-1 px-2.5 py-1 transition-colors ${
                      previewTab === "demo"
                        ? "bg-accent text-foreground"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <Video className="size-3" />
                    Demo Video
                  </button>
                  <button
                    type="button"
                    onClick={() => setPreviewTab("live")}
                    className={`inline-flex items-center gap-1 px-2.5 py-1 transition-colors ${
                      previewTab === "live"
                        ? "bg-accent text-foreground"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <Eye className="size-3" />
                    Live Preview
                  </button>
                </div>
              ) : (
                <>
                  <Camera className="size-3.5 text-muted-foreground" />
                  <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                    Live Preview
                  </p>
                </>
              )}
            </div>

            {previewTab === "demo" && hasDemoVideo ? (
              <div className="rounded-lg border border-border overflow-hidden bg-black">
                <video
                  src={task.demo_video_url ?? undefined}
                  controls
                  className="w-full max-h-[300px]"
                  preload="metadata"
                />
              </div>
            ) : previewTab === "demo" && !hasDemoVideo ? (
              <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-dashed border-border p-6 text-center">
                <Play className="size-8 text-muted-foreground/30 mx-auto mb-2" />
                <p className="text-xs text-muted-foreground">
                  No demo video available for this task.
                </p>
              </div>
            ) : (
              <CameraPreviewSection task={task} />
            )}
          </div>

          {/* Motor health (visible when Dora session is connected) */}
          <RobotMonitor />

        </div>
      </div>
    </div>
  );
}
