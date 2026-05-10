/**
 * Reusable hardware setup wizard — CAN scan, motor diagnostics, bimanual
 * arm identification (trigger/gripper squeeze), and camera labeling.
 *
 * All state and logic lives in the hardware store (runSetupWizard,
 * identifyLeaders, identifyFollowers, confirmCameraLabels, resetSetupWizard).
 * This component is pure UI.
 *
 * Used in both the Settings > Hardware Setup page and the task page
 * TaskHardwareSetup card.
 */

import { useMemo } from "react";
import { useHardwareStore } from "@/stores/hardwareStore";
import {
  cameraRoleDisplayName,
  DEFAULT_CAMERA_ROLES,
  FALLBACK_CAMERA_ROLES,
} from "@/lib/tauri";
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
  AlertCircle,
  Check,
  CheckCircle2,
  Zap,
  Fingerprint,
  Cable,
  Camera,
} from "lucide-react";

interface HardwareWizardProps {
  /** When provided, camera labeling step uses these task-specific roles. */
  taskCameraRoles?: string[];
  /** Slightly smaller styling for embedding in task page cards. */
  compact?: boolean;
}

export function HardwareWizard({ taskCameraRoles, compact }: HardwareWizardProps) {
  const profile = useHardwareStore((s) => s.profile);
  const setupWizardStep = useHardwareStore((s) => s.setupWizardStep);
  const setupWizardError = useHardwareStore((s) => s.setupWizardError);
  const setupLeaderInterfaces = useHardwareStore((s) => s.setupLeaderInterfaces);
  const setupFollowerInterfaces = useHardwareStore((s) => s.setupFollowerInterfaces);
  const suggestedCameraRoles = useHardwareStore((s) => s.suggestedCameraRoles);
  const setupWizardDiagnostics = useHardwareStore((s) => s.setupWizardDiagnostics);

  const runSetupWizard = useHardwareStore((s) => s.runSetupWizard);
  const identifyLeaders = useHardwareStore((s) => s.identifyLeaders);
  const identifyFollowers = useHardwareStore((s) => s.identifyFollowers);
  const confirmCameraLabels = useHardwareStore((s) => s.confirmCameraLabels);
  const resetSetupWizard = useHardwareStore((s) => s.resetSetupWizard);
  const setCameraAssignment = useHardwareStore((s) => s.setCameraAssignment);

  // Sort cameras by stable device_id so list/dropdown order is deterministic
  // across reboots — /dev/videoN indices shuffle after USB re-enumeration.
  const cameras = useMemo(
    () => [...(profile?.cameras ?? [])].sort((a, b) => a.device_id.localeCompare(b.device_id)),
    [profile?.cameras],
  );
  const canInterfaces = profile?.can_interfaces ?? [];
  const assignments = profile?.camera_assignments ?? {};

  // Compute required camera roles from task or defaults
  const requiredRoles = useMemo(() => {
    if (taskCameraRoles && taskCameraRoles.length > 0) return taskCameraRoles;
    const robotType = profile?.inferred_robot_type ?? "";
    return DEFAULT_CAMERA_ROLES[robotType] ?? FALLBACK_CAMERA_ROLES;
  }, [taskCameraRoles, profile?.inferred_robot_type]);

  // Status summary computations
  const canUp = canInterfaces.filter((i) => i.state === "up").length;
  const canDown = canInterfaces.length - canUp;
  // Only count assignments that point to a connected camera
  const connectedDeviceIds = useMemo(
    () => new Set(cameras.filter((c) => c.grab_test_passed).map((c) => c.device_id)),
    [cameras],
  );
  const assignedCount = requiredRoles.filter(
    (r) => !!assignments[r] && connectedDeviceIds.has(assignments[r]),
  ).length;
  const unassignedCount = requiredRoles.length - assignedCount;
  const unassignedRoleNames = requiredRoles
    .filter((r) => !assignments[r] || !connectedDeviceIds.has(assignments[r]))
    .map(cameraRoleDisplayName);

  // Use task-specific camera roles in the labeling step when provided,
  // filtering suggestions to only roles the task cares about.
  const effectiveSuggestions = useMemo(() => {
    if (!taskCameraRoles || taskCameraRoles.length === 0) return suggestedCameraRoles;
    const taskRoleSet = new Set(taskCameraRoles);
    return suggestedCameraRoles.filter((s) => taskRoleSet.has(s.role));
  }, [taskCameraRoles, suggestedCameraRoles]);

  const isListening =
    setupWizardStep === "scanning" ||
    setupWizardStep === "trigger_listening" ||
    setupWizardStep === "gripper_listening";

  const showStatusSummary =
    setupWizardStep === "idle" || setupWizardStep === "complete";

  const textSm = compact ? "text-[12px]" : "text-[13px]";
  const textXs = compact ? "text-[10px]" : "text-[11px]";
  const btnH = compact ? "h-6 text-[10px]" : "h-7 text-[11px]";

  // Determine per-line status
  const canStatus: "good" | "warn" | "none" =
    canInterfaces.length === 0 ? "none" : canDown > 0 ? "warn" : "good";
  const camStatus: "good" | "warn" | "none" =
    cameras.length === 0 ? "none" : unassignedCount > 0 ? "warn" : "good";

  return (
    <div className="rounded-lg border border-border bg-surface/50 p-3 space-y-2.5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Zap className="size-3.5 text-primary" />
          <span className={`${textSm} font-medium`}>Setup Wizard</span>
        </div>
        <Button
          variant="outline"
          size="sm"
          className={btnH}
          onClick={() => runSetupWizard()}
          disabled={isListening}
        >
          {setupWizardStep === "scanning" ? (
            <>
              <Loader2 className="size-3 animate-spin" />
              Scanning...
            </>
          ) : isListening ? (
            <>
              <Loader2 className="size-3 animate-spin" />
              Listening...
            </>
          ) : (
            <>
              <Zap className="size-3" />
              Run Setup
            </>
          )}
        </Button>
      </div>

      <p className={`${textXs} text-muted-foreground`}>
        Scans for hardware, enables CAN interfaces, diagnoses motors, and assigns camera roles.
      </p>

      {/* Status summary — shown when wizard is idle or complete */}
      {showStatusSummary && profile && (
        <div className="space-y-1.5">
          {/* Arms / CAN status */}
          <div className="flex items-center gap-2">
            <div className={`w-2 h-2 rounded-full shrink-0 ${
              canStatus === "good" ? "bg-green-500" :
              canStatus === "warn" ? "bg-yellow-500" :
              "bg-gray-400"
            }`} />
            <Cable className="size-3 text-muted-foreground shrink-0" />
            <span className={`${textXs} ${canStatus === "none" ? "text-muted-foreground" : ""}`}>
              {canInterfaces.length === 0 ? (
                "No robot arms connected"
              ) : canDown === 0 ? (
                `${canInterfaces.length} arm interface${canInterfaces.length !== 1 ? "s" : ""} ready`
              ) : canUp > 0 ? (
                `${canDown} of ${canInterfaces.length} interface${canDown !== 1 ? "s" : ""} down`
              ) : (
                `${canInterfaces.length} interface${canInterfaces.length !== 1 ? "s" : ""} detected, none enabled`
              )}
            </span>
          </div>

          {/* Cameras status */}
          <div className="flex items-start gap-2">
            <div className={`w-2 h-2 rounded-full shrink-0 mt-[3px] ${
              camStatus === "good" ? "bg-green-500" :
              camStatus === "warn" ? "bg-yellow-500" :
              "bg-gray-400"
            }`} />
            <Camera className="size-3 text-muted-foreground shrink-0 mt-[1px]" />
            <div className={`${textXs} ${camStatus === "none" ? "text-muted-foreground" : ""}`}>
              {cameras.length === 0 ? (
                <span>No cameras detected</span>
              ) : unassignedCount === 0 ? (
                <span>All {requiredRoles.length} camera role{requiredRoles.length !== 1 ? "s" : ""} assigned</span>
              ) : (
                <>
                  <span>
                    {unassignedCount} more camera{unassignedCount !== 1 ? "s" : ""} needed
                  </span>
                  <span className="text-muted-foreground">
                    {" "}({assignedCount}/{requiredRoles.length} assigned)
                  </span>
                  {!compact && (
                    <p className="text-muted-foreground mt-0.5">
                      Missing: {unassignedRoleNames.join(", ")}
                    </p>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Trigger prompt -- bimanual leader identification */}
      {setupWizardStep === "trigger_prompt" && setupLeaderInterfaces.length >= 2 && (
        <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-center space-y-2.5">
          <div className="flex justify-center">
            <div className="w-8 h-8 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
              <Fingerprint className="size-5 text-blue-600" />
            </div>
          </div>
          <p className={`${textSm} font-medium text-blue-700 dark:text-blue-400`}>
            Squeeze the trigger on the LEFT leader arm
          </p>
          <p className={`${textXs} text-blue-600 dark:text-blue-300`}>
            Two leaders detected on {setupLeaderInterfaces.join(", ")}. Squeeze to identify left vs right.
          </p>
          <Button
            variant="outline"
            size="sm"
            className={btnH}
            onClick={() => identifyLeaders(setupLeaderInterfaces)}
          >
            Ready — Start Listening
          </Button>
        </div>
      )}

      {/* Trigger listening -- actively waiting */}
      {setupWizardStep === "trigger_listening" && (
        <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-center space-y-2">
          <div className="flex justify-center">
            <div className="w-8 h-8 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
              <Fingerprint className="size-5 text-blue-600" />
            </div>
          </div>
          <p className={`${textSm} font-medium text-blue-700 dark:text-blue-400`}>
            Squeeze the trigger on the LEFT leader arm now...
          </p>
          <p className={`${textXs} text-blue-600 dark:text-blue-300`}>
            Listening on all leader arms...
          </p>
        </div>
      )}

      {/* Gripper prompt -- bimanual follower identification */}
      {setupWizardStep === "gripper_prompt" && setupFollowerInterfaces.length >= 2 && (
        <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-center space-y-2.5">
          <div className="flex justify-center">
            <div className="w-8 h-8 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
              <Fingerprint className="size-5 text-blue-600" />
            </div>
          </div>
          <p className={`${textSm} font-medium text-blue-700 dark:text-blue-400`}>
            Squeeze the gripper on the LEFT follower arm
          </p>
          <p className={`${textXs} text-blue-600 dark:text-blue-300`}>
            Two followers detected on {setupFollowerInterfaces.join(", ")}. Squeeze to identify left vs right.
          </p>
          <Button
            variant="outline"
            size="sm"
            className={btnH}
            onClick={() => identifyFollowers(setupFollowerInterfaces)}
          >
            Ready — Start Listening
          </Button>
        </div>
      )}

      {/* Gripper listening -- actively waiting */}
      {setupWizardStep === "gripper_listening" && (
        <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-center space-y-2">
          <div className="flex justify-center">
            <div className="w-8 h-8 rounded-full bg-blue-500/20 flex items-center justify-center animate-pulse">
              <Fingerprint className="size-5 text-blue-600" />
            </div>
          </div>
          <p className={`${textSm} font-medium text-blue-700 dark:text-blue-400`}>
            Squeeze the gripper on the LEFT follower arm now...
          </p>
          <p className={`${textXs} text-blue-600 dark:text-blue-300`}>
            Listening for gripper input...
          </p>
        </div>
      )}

      {/* Camera labeling step */}
      {setupWizardStep === "camera_labeling" && effectiveSuggestions.length > 0 && (
        <div className="space-y-2.5">
          <p className={`${textXs} font-medium`}>Assign cameras to roles:</p>
          <div className="space-y-2">
            {effectiveSuggestions.map((suggestion) => {
              // Only show as assigned if the role actually exists in the
              // profile's assignments — never fall back to suggestion.device_id
              // which may not have been persisted (auto-assign is best-effort).
              const currentAssignment = profile?.camera_assignments[suggestion.role] ?? null;
              const isAssignedToConnectedCamera =
                currentAssignment != null &&
                cameras.some((c) => c.device_id === currentAssignment);
              return (
                <div key={suggestion.role} className="flex items-center gap-2">
                  <span className={`${textXs} w-36 truncate`}>
                    {taskCameraRoles ? cameraRoleDisplayName(suggestion.role) : suggestion.display_name}
                  </span>
                  <Select
                    value={isAssignedToConnectedCamera ? currentAssignment : "unassigned"}
                    onValueChange={(val) => {
                      if (val === "unassigned") {
                        if (currentAssignment) {
                          void setCameraAssignment(currentAssignment, null);
                        }
                      } else {
                        void setCameraAssignment(val, suggestion.role);
                      }
                    }}
                  >
                    <SelectTrigger className={`${btnH} flex-1`}>
                      <SelectValue placeholder="Select camera..." />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="unassigned">Unassigned</SelectItem>
                      {cameras.map((cam) => (
                        <SelectItem key={cam.device_id} value={cam.device_id}>
                          {cam.name} ({cam.device_path})
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              );
            })}
          </div>
          <Button
            variant="default"
            size="sm"
            className={`${btnH} w-full`}
            onClick={() => confirmCameraLabels()}
          >
            <Check className="size-3" />
            Confirm Camera Assignments
          </Button>
        </div>
      )}

      {/* Wizard diagnostics summary */}
      {setupWizardDiagnostics.length > 0 && setupWizardStep !== "scanning" && (
        <div className="space-y-1 mt-1">
          {setupWizardDiagnostics.map(([iface, diag]) => {
            const motorCount = diag.motors.filter((m) => m.responded).length;
            return (
              <div key={iface} className="flex items-center gap-2 text-[11px]">
                <div className={`w-2 h-2 rounded-full ${diag.inferred_role ? "bg-green-500" : "bg-gray-400"}`} />
                <span className="font-mono">{iface}</span>
                <span className="text-muted-foreground">
                  {diag.inferred_role === "leader" ? "Leader" : diag.inferred_role === "follower" ? "Follower" : "Unknown"}
                </span>
                <span className="text-[10px] text-muted-foreground ml-auto">
                  {motorCount}/6 motors
                </span>
              </div>
            );
          })}
        </div>
      )}

      {/* Complete */}
      {setupWizardStep === "complete" && (
        <div className="flex items-center gap-2 text-[11px] text-green-600">
          <CheckCircle2 className="size-3.5" />
          <span>Setup wizard complete</span>
        </div>
      )}

      {/* Error */}
      {setupWizardStep === "error" && setupWizardError && (
        <div className="space-y-2">
          <div className={`flex items-center gap-2 ${textXs} text-destructive`}>
            <AlertCircle className="size-3.5" />
            <span>{setupWizardError}</span>
          </div>
          <Button
            variant="outline"
            size="sm"
            className={btnH}
            onClick={() => resetSetupWizard()}
          >
            Try Again
          </Button>
        </div>
      )}
    </div>
  );
}
