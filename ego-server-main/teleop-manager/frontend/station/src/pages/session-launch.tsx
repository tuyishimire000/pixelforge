/**
 * Session Launch Wizard — full-screen pre-flight flow.
 *
 * Replaces the fragmented hardware wizard + session controls + manual navigation
 * with a single checklist that auto-executes top-to-bottom:
 *
 *   1. Scan Hardware — detect CAN interfaces + cameras
 *   2. Enable CAN — bring all interfaces up
 *   3. Identify Arms — left/right leader + follower (bimanual only)
 *   4. Assign Cameras — interactive step with previews
 *   5. Pre-flight Checks — validate everything
 *   6. Start Session — generate YAML, start daemon + dataflow
 *   → Auto-navigate to recording page
 *
 * State is local (useReducer) since this is a transient flow.
 * All hardware/session actions delegate to existing store actions.
 */

import { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { useHardwareStore } from "@/stores/hardwareStore";
import { useSessionStore } from "@/stores/sessionStore";
import { useTaskStore } from "@/stores/taskStore";
import {
  commands,
  getActiveCameraRoles,
  cameraRoleDisplayName,
} from "@/lib/tauri";
import { Switch } from "@/components/ui/switch";
import { CameraPreviewThumbnail } from "@/components/camera-preview-thumbnail";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Loader2,
  CheckCircle2,
  XCircle,
  ChevronDown,
  ChevronRight,
  ArrowLeft,
  Fingerprint,
  RotateCcw,
} from "lucide-react";
import type { PreflightCheck, SessionProgress } from "@/lib/types";

// ---------------------------------------------------------------------------
// Step definitions
// ---------------------------------------------------------------------------

type StepId =
  | "scan"
  | "enable_can"
  | "identify_arms"
  | "assign_cameras"
  | "preflight"
  | "start_session";

type StepStatus = "pending" | "running" | "done" | "skipped" | "error" | "waiting";

interface WizardStep {
  id: StepId;
  label: string;
  status: StepStatus;
  error?: string;
  /** Whether the step detail section is expanded */
  expanded: boolean;
}

const INITIAL_STEPS: WizardStep[] = [
  { id: "scan", label: "Scan Hardware", status: "pending", expanded: false },
  { id: "enable_can", label: "Enable CAN", status: "pending", expanded: false },
  { id: "identify_arms", label: "Identify Arms", status: "pending", expanded: false },
  { id: "assign_cameras", label: "Confirm Camera Layout", status: "pending", expanded: false },
  { id: "preflight", label: "Pre-flight Checks", status: "pending", expanded: false },
  { id: "start_session", label: "Start Session", status: "pending", expanded: false },
];

// ---------------------------------------------------------------------------
// Step status icon
// ---------------------------------------------------------------------------

function StepIcon({ status }: { status: StepStatus }) {
  switch (status) {
    case "running":
      return <Loader2 className="size-5 text-blue-500 animate-spin" />;
    case "done":
      return <CheckCircle2 className="size-5 text-emerald-500" />;
    case "skipped":
      return <CheckCircle2 className="size-5 text-muted-foreground" />;
    case "error":
      return <XCircle className="size-5 text-destructive" />;
    case "waiting":
      return (
        <div className="size-5 rounded-full border-2 border-blue-500 flex items-center justify-center">
          <div className="size-2 rounded-full bg-blue-500" />
        </div>
      );
    default:
      return <div className="size-5 rounded-full border-2 border-border" />;
  }
}

// ---------------------------------------------------------------------------
// Camera assignment sub-component (interactive step)
// ---------------------------------------------------------------------------

interface CameraAssignmentProps {
  onAllAssigned: () => void;
}

function CameraAssignment({ onAllAssigned }: CameraAssignmentProps) {
  const profile = useHardwareStore((s) => s.profile);
  const setCameraAssignment = useHardwareStore((s) => s.setCameraAssignment);
  const taskContext = useTaskStore((s) => s.taskContext);
  const [usePyrealsense, setUsePyrealsense] = useState(
    () => taskContext?.use_pyrealsense ?? false,
  );

  const taskCameraNames = useMemo(() => {
    if (!taskContext) return null;
    return taskContext.cameras.length > 0 ? taskContext.cameras : null;
  }, [taskContext]);

  const cameraRoles = useMemo(
    () => getActiveCameraRoles(profile?.inferred_robot_type ?? null, taskCameraNames),
    [profile?.inferred_robot_type, taskCameraNames],
  );

  const cameras = profile?.cameras ?? [];
  const assignments = profile?.camera_assignments ?? {};

  const deviceToRole = useMemo(() => {
    const map: Record<string, string> = {};
    for (const [role, deviceId] of Object.entries(assignments)) {
      if (cameraRoles.includes(role)) {
        map[deviceId] = role;
      }
    }
    return map;
  }, [assignments, cameraRoles]);

  const assignedRoles = useMemo(
    () => new Set(Object.values(deviceToRole)),
    [deviceToRole],
  );

  const allAssigned = cameraRoles.every((r) => assignedRoles.has(r));

  const handleRoleChange = async (deviceId: string, value: string) => {
    await setCameraAssignment(deviceId, value === "__none__" ? null : value);
  };

  if (cameras.length === 0) {
    return (
      <p className="text-[12px] text-muted-foreground py-2">
        No cameras detected. Connect cameras and retry.
      </p>
    );
  }

  return (
    <div className="space-y-3 py-2">
      {cameras.map((cam) => {
        const role = deviceToRole[cam.device_id] ?? null;
        return (
          <div key={cam.device_id} className="flex items-start gap-3">
            <div className="w-[120px] shrink-0">
              <CameraPreviewThumbnail
                devicePath={cam.grab_test_passed ? cam.device_path : null}
                role={role ?? cam.device_id}
              />
            </div>
            <div className="flex-1 min-w-0 space-y-1">
              <div className="flex items-center gap-1.5">
                <span
                  className={`size-2 rounded-full shrink-0 ${
                    role ? "bg-emerald-500" : "bg-muted-foreground/30"
                  }`}
                />
                <span className="text-[12px] font-medium truncate">
                  {cam.name}
                </span>
                <span className="text-[10px] text-muted-foreground/50 font-mono truncate">
                  {cam.device_path}
                </span>
              </div>
              <Select
                value={role ?? "__none__"}
                onValueChange={(v) => {
                  void handleRoleChange(cam.device_id, v);
                }}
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
          </div>
        );
      })}

      {/* RealSense SDK toggle — only shown when Intel cameras are detected */}
      {cameras.some((c) => c.vendor_id === "8086") && (
        <div className="flex items-center justify-between rounded-md border border-border/50 px-3 py-2">
          <div className="space-y-0.5">
            <p className="text-[12px] font-medium">
              RealSense Capture Mode
            </p>
            <p className="text-[10px] text-muted-foreground">
              {usePyrealsense
                ? "Using RealSense SDK — higher quality, more USB bandwidth"
                : "Using V4L2 — lower quality, less USB bandwidth"}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className={`text-[10px] font-medium ${usePyrealsense ? "text-muted-foreground" : "text-foreground"}`}>
              V4L2
            </span>
            <Switch
              checked={usePyrealsense}
              onCheckedChange={(checked) => {
                setUsePyrealsense(checked);
                void commands.setUsePyrealsense(checked);
              }}
            />
            <span className={`text-[10px] font-medium ${usePyrealsense ? "text-foreground" : "text-muted-foreground"}`}>
              RealSense
            </span>
          </div>
        </div>
      )}

      {allAssigned && (
        <Button
          variant="default"
          size="sm"
          className="w-full"
          onClick={onAllAssigned}
        >
          <CheckCircle2 className="size-3.5" />
          Confirm Camera Layout
        </Button>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Preflight sub-checks display
// ---------------------------------------------------------------------------

function PreflightSubChecks({ checks }: { checks: PreflightCheck[] }) {
  if (checks.length === 0) return null;

  return (
    <div className="space-y-1 py-1">
      {checks.map((check) => (
        <div key={check.id} className="flex items-center gap-2 text-[12px]">
          {check.status.type === "checking" && (
            <Loader2 className="size-3.5 text-blue-500 animate-spin shrink-0" />
          )}
          {check.status.type === "passed" && (
            <CheckCircle2 className="size-3.5 text-emerald-500 shrink-0" />
          )}
          {check.status.type === "warning" && (
            <CheckCircle2 className="size-3.5 text-amber-500 shrink-0" />
          )}
          {check.status.type === "failed" && (
            <XCircle className="size-3.5 text-destructive shrink-0" />
          )}
          <span className="text-muted-foreground">{check.label}</span>
          {check.status.type === "warning" && (
            <span className="text-[11px] text-amber-500 ml-auto truncate max-w-[200px]">
              {check.status.message}
            </span>
          )}
          {check.status.type === "failed" && (
            <span className="text-[11px] text-destructive ml-auto truncate max-w-[200px]">
              {check.status.message}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Startup sub-steps display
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

function StartupSubSteps({ progress }: { progress: SessionProgress[] }) {
  return (
    <div className="space-y-1 py-1">
      {STARTUP_STEPS.map((step) => {
        const p = progress.find((x) => x.step === step.key);
        const isComplete = p?.status === "complete";
        const isInProgress = p?.status === "in_progress";
        const isFailed = p?.status === "failed";

        return (
          <div key={step.key} className="flex items-start gap-2 text-[12px]">
            <div className="mt-0.5 shrink-0">
              {isInProgress && (
                <Loader2 className="size-3.5 text-blue-500 animate-spin" />
              )}
              {isComplete && (
                <CheckCircle2 className="size-3.5 text-emerald-500" />
              )}
              {isFailed && (
                <XCircle className="size-3.5 text-destructive" />
              )}
              {!p && (
                <div className="size-3.5 rounded-full border-2 border-border" />
              )}
            </div>
            <div className="flex-1 min-w-0">
              <span
                className={
                  isInProgress
                    ? "font-medium text-foreground"
                    : isComplete
                      ? "text-muted-foreground"
                      : isFailed
                        ? "text-destructive font-medium"
                        : "text-muted-foreground"
                }
              >
                {step.label}
              </span>
              {p?.message && (
                <p className="text-[11px] text-muted-foreground mt-0.5">
                  {p.message}
                </p>
              )}
              {isFailed && p?.error && (
                <p className="text-[11px] text-destructive mt-0.5 truncate max-w-[260px]">
                  {p.error}
                </p>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Arm identification sub-component (interactive for bimanual)
// ---------------------------------------------------------------------------

interface ArmIdentificationProps {
  onComplete: () => void;
  onError: (msg: string) => void;
}

function ArmIdentification({ onComplete, onError }: ArmIdentificationProps) {
  const setupWizardStep = useHardwareStore((s) => s.setupWizardStep);
  const setupLeaderInterfaces = useHardwareStore((s) => s.setupLeaderInterfaces);
  const setupFollowerInterfaces = useHardwareStore((s) => s.setupFollowerInterfaces);
  const identifyLeaders = useHardwareStore((s) => s.identifyLeaders);
  const identifyFollowers = useHardwareStore((s) => s.identifyFollowers);

  const completedRef = useRef(false);

  // When the hardware store step transitions to camera_labeling or complete, the arm ID is done
  useEffect(() => {
    if (completedRef.current) return;
    if (setupWizardStep === "camera_labeling" || setupWizardStep === "complete") {
      completedRef.current = true;
      onComplete();
    } else if (setupWizardStep === "error") {
      onError("Arm identification failed. Check arms and retry.");
    }
  }, [setupWizardStep, onComplete, onError]);

  // Trigger prompt
  if (setupWizardStep === "trigger_prompt" && setupLeaderInterfaces.length >= 2) {
    return (
      <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-4 text-center space-y-3 my-2">
        <div className="flex justify-center">
          <div className="w-10 h-10 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
            <Fingerprint className="size-6 text-blue-600" />
          </div>
        </div>
        <p className="text-[13px] font-medium text-blue-700 dark:text-blue-400">
          Squeeze the trigger on the LEFT leader arm
        </p>
        <p className="text-[11px] text-blue-600 dark:text-blue-300">
          Two leaders on {setupLeaderInterfaces.join(", ")}. Squeeze to identify left vs right.
        </p>
        <Button
          size="lg"
          className="w-full text-[14px] font-semibold"
          onClick={() => identifyLeaders(setupLeaderInterfaces)}
        >
          Ready — Start Listening
        </Button>
      </div>
    );
  }

  // Trigger listening
  if (setupWizardStep === "trigger_listening") {
    return (
      <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-4 text-center space-y-2 my-2">
        <div className="flex justify-center">
          <div className="w-10 h-10 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
            <Fingerprint className="size-6 text-blue-600" />
          </div>
        </div>
        <p className="text-[13px] font-medium text-blue-700 dark:text-blue-400">
          Squeeze the trigger on the LEFT leader arm now...
        </p>
        <p className="text-[11px] text-blue-600 dark:text-blue-300">
          Listening on all leader arms...
        </p>
      </div>
    );
  }

  // Gripper prompt
  if (setupWizardStep === "gripper_prompt" && setupFollowerInterfaces.length >= 2) {
    return (
      <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-4 text-center space-y-3 my-2">
        <div className="flex justify-center">
          <div className="w-10 h-10 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
            <Fingerprint className="size-6 text-blue-600" />
          </div>
        </div>
        <p className="text-[13px] font-medium text-blue-700 dark:text-blue-400">
          Squeeze the gripper on the LEFT follower arm
        </p>
        <p className="text-[11px] text-blue-600 dark:text-blue-300">
          Two followers on {setupFollowerInterfaces.join(", ")}. Squeeze to identify left vs right.
        </p>
        <Button
          size="lg"
          className="w-full text-[14px] font-semibold"
          onClick={() => identifyFollowers(setupFollowerInterfaces)}
        >
          Ready — Start Listening
        </Button>
      </div>
    );
  }

  // Gripper listening
  if (setupWizardStep === "gripper_listening") {
    return (
      <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-4 text-center space-y-2 my-2">
        <div className="flex justify-center">
          <div className="w-10 h-10 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
            <Fingerprint className="size-6 text-blue-600" />
          </div>
        </div>
        <p className="text-[13px] font-medium text-blue-700 dark:text-blue-400">
          Squeeze the gripper on the LEFT follower arm now...
        </p>
        <p className="text-[11px] text-blue-600 dark:text-blue-300">
          Listening for gripper input...
        </p>
      </div>
    );
  }

  return null;
}

// ---------------------------------------------------------------------------
// Main wizard page
// ---------------------------------------------------------------------------

export function SessionLaunchPage() {
  const navigate = useSessionStore((s) => s.navigate);
  const taskContext = useTaskStore((s) => s.taskContext);

  // Hardware store
  const scan = useHardwareStore((s) => s.scan);
  const enableCanBatch = useHardwareStore((s) => s.enableCanBatch);
  const runSetupWizard = useHardwareStore((s) => s.runSetupWizard);
  const completeSetup = useHardwareStore((s) => s.completeSetup);

  // Session store
  const runPreflightChecks = useSessionStore((s) => s.runPreflightChecks);
  const preflightChecks = useSessionStore((s) => s.preflightChecks);
  const startSession = useSessionStore((s) => s.startSession);
  const startupProgress = useSessionStore((s) => s.startupProgress);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const crashError = useSessionStore((s) => s.crashError);

  // Wizard state
  const [steps, setSteps] = useState<WizardStep[]>(INITIAL_STEPS);
  const executingRef = useRef(false);
  const mountedRef = useRef(true);

  // Task info
  const taskName = taskContext?.task_description ?? "Session Launch";

  // Determine camera roles for this task
  const taskCameraNames = useMemo(() => {
    if (!taskContext) return null;
    return taskContext.cameras.length > 0 ? taskContext.cameras : null;
  }, [taskContext]);

  // Helper: update a step
  const updateStep = useCallback(
    (id: StepId, patch: Partial<WizardStep>) => {
      setSteps((prev) =>
        prev.map((s) => (s.id === id ? { ...s, ...patch } : s)),
      );
    },
    [],
  );

  // Helper: toggle expand
  const toggleExpand = useCallback((id: StepId) => {
    setSteps((prev) =>
      prev.map((s) =>
        s.id === id ? { ...s, expanded: !s.expanded } : s,
      ),
    );
  }, []);

  // -------------------------------------------------------------------
  // Step execution orchestrator
  // -------------------------------------------------------------------

  type StepResult = "done" | "waiting" | "failed";

  const executeStep = useCallback(
    async (stepId: StepId): Promise<StepResult> => {
      if (!mountedRef.current) return "failed";

      switch (stepId) {
        case "scan": {
          updateStep("scan", { status: "running" });
          try {
            await scan();

            // Hardware clearance check after scan
            const scanned = useHardwareStore.getState().profile;
            if (scanned) {
              const canCount = scanned.can_interfaces?.length ?? 0;
              const camCount = scanned.cameras?.length ?? 0;
              const robotType = scanned.inferred_robot_type;
              const issues: string[] = [];

              if (robotType === "bimanual" || canCount >= 4) {
                // Bimanual: need 4 CAN (2 leaders + 2 followers) and 3 cameras
                if (canCount < 4) {
                  issues.push(`Need 4 CAN interfaces for bimanual, found ${canCount}`);
                }
                if (camCount < 3) {
                  issues.push(`Need at least 3 cameras for bimanual, found ${camCount}`);
                }
              } else if (robotType === "single_arm" || canCount >= 2) {
                // Single arm: need 2 CAN (1 leader + 1 follower) and 1 camera
                if (canCount < 2) {
                  issues.push(`Need 2 CAN interfaces for single arm, found ${canCount}`);
                }
                if (camCount < 1) {
                  issues.push(`Need at least 1 camera, found ${camCount}`);
                }
              }

              if (issues.length > 0) {
                updateStep("scan", {
                  status: "error",
                  error: issues.join(". "),
                  expanded: true,
                });
                return "failed";
              }
            }

            updateStep("scan", { status: "done" });
            return "done";
          } catch (err) {
            updateStep("scan", {
              status: "error",
              error: err instanceof Error ? err.message : String(err),
              expanded: true,
            });
            return "failed";
          }
        }

        case "enable_can": {
          // Check if there are any CAN interfaces to enable
          const hw = useHardwareStore.getState();
          const canInterfaces = hw.profile?.can_interfaces ?? [];
          const downInterfaces = canInterfaces.filter((i) => i.state !== "up");

          if (canInterfaces.length === 0) {
            updateStep("enable_can", { status: "skipped" });
            return "done";
          }
          if (downInterfaces.length === 0) {
            updateStep("enable_can", { status: "done" });
            return "done";
          }

          updateStep("enable_can", { status: "running" });
          try {
            await enableCanBatch();
            // Check results
            const afterHw = useHardwareStore.getState();
            const stillDown = (afterHw.profile?.can_interfaces ?? []).filter(
              (i) => i.state !== "up",
            );
            if (stillDown.length > 0) {
              updateStep("enable_can", {
                status: "error",
                error: `${stillDown.length} interface(s) failed to enable: ${stillDown.map((i) => i.name).join(", ")}`,
                expanded: true,
              });
              return "failed";
            }
            updateStep("enable_can", { status: "done" });
            return "done";
          } catch (err) {
            updateStep("enable_can", {
              status: "error",
              error: err instanceof Error ? err.message : String(err),
              expanded: true,
            });
            return "failed";
          }
        }

        case "identify_arms": {
          // Check if bimanual identification is needed
          const hw = useHardwareStore.getState();
          const canCount = hw.profile?.can_interfaces?.length ?? 0;
          if (canCount < 4) {
            updateStep("identify_arms", { status: "skipped" });
            return "done";
          }

          // Check if arms are already identified
          const allIdentified = (hw.profile?.can_interfaces ?? []).every(
            (i) => i.device_role,
          );
          if (allIdentified && (hw.profile?.arm_type_confirmed || (hw.profile?.arm_identifications?.length ?? 0) >= 4)) {
            updateStep("identify_arms", { status: "done" });
            return "done";
          }

          // Need to run setup wizard which handles trigger/gripper identification
          updateStep("identify_arms", { status: "running", expanded: true });
          try {
            await runSetupWizard();
            updateStep("identify_arms", { status: "waiting", expanded: true });
            return "waiting"; // ArmIdentification callback will advance
          } catch (err) {
            updateStep("identify_arms", {
              status: "error",
              error: err instanceof Error ? err.message : String(err),
              expanded: true,
            });
            return "failed";
          }
        }

        case "assign_cameras": {
          // Always show camera layout for operator confirmation, even if
          // all roles are already assigned from a previous session.
          updateStep("assign_cameras", { status: "waiting", expanded: true });
          return "waiting"; // CameraAssignment callback will advance
        }

        case "preflight": {
          updateStep("preflight", { status: "running", expanded: true });
          try {
            await runPreflightChecks();
            const { preflightPassing: passing } = useSessionStore.getState();
            if (passing) {
              updateStep("preflight", { status: "done" });
              return "done";
            }
            updateStep("preflight", {
              status: "error",
              error: "Pre-flight checks failed",
              expanded: true,
            });
            return "failed";
          } catch (err) {
            updateStep("preflight", {
              status: "error",
              error: err instanceof Error ? err.message : String(err),
              expanded: true,
            });
            return "failed";
          }
        }

        case "start_session": {
          updateStep("start_session", { status: "running", expanded: true });
          try {
            // Complete hardware setup first (stops previews, persists config)
            await completeSetup();
            await startSession();
            // Don't mark as done here — the session progress events will drive that
            return "done";
          } catch (err) {
            updateStep("start_session", {
              status: "error",
              error: err instanceof Error ? err.message : String(err),
              expanded: true,
            });
            return "failed";
          }
        }

        default:
          return "failed";
      }
    },
    [
      scan,
      enableCanBatch,
      runSetupWizard,
      runPreflightChecks,
      startSession,
      completeSetup,
      updateStep,
      taskCameraNames,
    ],
  );

  // -------------------------------------------------------------------
  // Auto-advance orchestrator
  // -------------------------------------------------------------------

  const advanceToStep = useCallback(
    async (idx: number) => {
      if (!mountedRef.current || executingRef.current) return;
      if (idx >= INITIAL_STEPS.length) return;

      executingRef.current = true;

      const stepId = INITIAL_STEPS[idx].id;
      const result = await executeStep(stepId);

      executingRef.current = false;

      if (!mountedRef.current) return;

      if (result === "done") {
        // Step completed — auto-advance to next
        advanceToStep(idx + 1);
      }
      // "waiting" — interactive step will advance via callback
      // "failed" — stop here, user can retry
    },
    [executeStep],
  );

  // Start execution on mount
  useEffect(() => {
    mountedRef.current = true;
    // Small delay to let the page render first
    const timer = setTimeout(() => {
      advanceToStep(0);
    }, 300);
    return () => {
      mountedRef.current = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // -------------------------------------------------------------------
  // Callbacks for interactive steps
  // -------------------------------------------------------------------

  // Arm identification completed
  const handleArmIdComplete = useCallback(() => {
    updateStep("identify_arms", { status: "done", expanded: false });
    // Find the index of identify_arms and advance to next
    const idx = INITIAL_STEPS.findIndex((s) => s.id === "identify_arms");
    advanceToStep(idx + 1);
  }, [updateStep, advanceToStep]);

  // Arm identification error
  const handleArmIdError = useCallback(
    (msg: string) => {
      updateStep("identify_arms", { status: "error", error: msg, expanded: true });
    },
    [updateStep],
  );

  // Camera assignment completed
  const handleCamerasAssigned = useCallback(() => {
    updateStep("assign_cameras", { status: "done", expanded: false });
    const idx = INITIAL_STEPS.findIndex((s) => s.id === "assign_cameras");
    advanceToStep(idx + 1);
  }, [updateStep, advanceToStep]);

  // -------------------------------------------------------------------
  // Track session startup progress → mark start_session done
  // -------------------------------------------------------------------

  useEffect(() => {
    const startStep = steps.find((s) => s.id === "start_session");
    if (startStep?.status !== "running") return;

    if (sessionStatus === "running") {
      updateStep("start_session", { status: "done" });
    } else if (sessionStatus === "crashed") {
      updateStep("start_session", {
        status: "error",
        error: crashError ?? "Session crashed during startup",
        expanded: true,
      });
    }
  }, [sessionStatus, crashError, steps, updateStep]);

  // -------------------------------------------------------------------
  // Auto-navigate to recording page when all steps done
  // -------------------------------------------------------------------

  useEffect(() => {
    const allDone = steps.every(
      (s) => s.status === "done" || s.status === "skipped",
    );
    if (!allDone) return;

    const timer = setTimeout(() => {
      navigate("record");
    }, 1000);
    return () => clearTimeout(timer);
  }, [steps, navigate]);

  // -------------------------------------------------------------------
  // Retry handler
  // -------------------------------------------------------------------

  const handleRetry = useCallback(
    (stepId: StepId) => {
      updateStep(stepId, { status: "pending", error: undefined, expanded: false });
      const idx = INITIAL_STEPS.findIndex((s) => s.id === stepId);
      advanceToStep(idx);
    },
    [updateStep, advanceToStep],
  );

  // -------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center gap-4 px-6 py-4 border-b border-border">
        <Button variant="ghost" size="sm" onClick={() => navigate("tasks")}>
          <ArrowLeft className="size-4" />
          Cancel
        </Button>
        <div className="min-w-0">
          <h1 className="font-serif text-lg font-medium tracking-tight truncate">
            {taskName}
          </h1>
          <p className="text-[12px] text-muted-foreground">Session Launch</p>
        </div>
      </div>

      {/* Centered checklist */}
      <div className="flex-1 flex items-start justify-center overflow-y-auto py-8 px-4">
        <div className="w-full max-w-lg space-y-1">
          {steps.map((step) => {
            const isInteractive =
              (step.id === "identify_arms" && step.status === "waiting") ||
              (step.id === "assign_cameras" && step.status === "waiting");
            const hasDetail =
              step.expanded &&
              (step.error ||
                step.id === "assign_cameras" ||
                step.id === "identify_arms" ||
                step.id === "preflight" ||
                step.id === "start_session");
            const canExpand =
              step.status === "done" || step.status === "error" || isInteractive;

            return (
              <div key={step.id}>
                {/* Step row */}
                <button
                  type="button"
                  onClick={() => canExpand && toggleExpand(step.id)}
                  className={`w-full flex items-center gap-3 px-4 py-3 rounded-lg transition-colors text-left ${
                    step.status === "running" || isInteractive
                      ? "bg-accent/50"
                      : step.status === "error"
                        ? "bg-destructive/5"
                        : "hover:bg-accent/30"
                  }`}
                  disabled={!canExpand}
                >
                  <StepIcon status={step.status} />

                  <span
                    className={`text-sm flex-1 ${
                      step.status === "running" || isInteractive
                        ? "font-medium text-foreground"
                        : step.status === "done" || step.status === "skipped"
                          ? "text-muted-foreground"
                          : step.status === "error"
                            ? "text-destructive font-medium"
                            : "text-muted-foreground"
                    }`}
                  >
                    {step.label}
                    {step.status === "skipped" && (
                      <span className="text-[11px] text-muted-foreground/60 ml-2">
                        skipped
                      </span>
                    )}
                  </span>

                  {canExpand && (
                    <span className="text-muted-foreground">
                      {step.expanded ? (
                        <ChevronDown className="size-4" />
                      ) : (
                        <ChevronRight className="size-4" />
                      )}
                    </span>
                  )}
                </button>

                {/* Expandable detail */}
                {hasDetail && (
                  <div className="pl-12 pr-4 pb-2">
                    {/* Error message + retry */}
                    {step.error && (
                      <div className="space-y-2">
                        <p className="text-[12px] text-destructive">
                          {step.error}
                        </p>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleRetry(step.id);
                          }}
                        >
                          <RotateCcw className="size-3.5" />
                          Retry
                        </Button>
                      </div>
                    )}

                    {/* Arm identification interactive UI */}
                    {step.id === "identify_arms" && step.status === "waiting" && (
                      <ArmIdentification
                        onComplete={handleArmIdComplete}
                        onError={handleArmIdError}
                      />
                    )}

                    {/* Camera assignment interactive UI */}
                    {step.id === "assign_cameras" && step.status === "waiting" && (
                      <CameraAssignment onAllAssigned={handleCamerasAssigned} />
                    )}

                    {/* Preflight sub-checks */}
                    {step.id === "preflight" &&
                      (step.status === "done" || step.status === "error") && (
                        <PreflightSubChecks checks={preflightChecks} />
                      )}

                    {/* Startup sub-steps */}
                    {step.id === "start_session" &&
                      (step.status === "running" || step.status === "done" || step.status === "error") && (
                        <StartupSubSteps progress={startupProgress} />
                      )}
                  </div>
                )}
              </div>
            );
          })}

          {/* All done indicator */}
          {steps.every((s) => s.status === "done" || s.status === "skipped") && (
            <div className="flex items-center justify-center gap-2 py-4 text-emerald-500">
              <CheckCircle2 className="size-5" />
              <span className="text-sm font-medium">
                All checks passed — navigating to recording...
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
