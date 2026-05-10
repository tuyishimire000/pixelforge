/**
 * Task-scoped hardware setup — progressive disclosure component.
 *
 * Replaces the old HardwareRequirements + HardwareChecklist + CompatBadge
 * trifecta in TaskDetailPanel. Shows only what's blocking for THIS task
 * and lets the operator fix everything inline — no page navigation needed.
 *
 * Sections auto-expand when they have errors and disappear when resolved.
 * When everything is green, collapses to a compact "Ready" banner.
 */

import { useState, useMemo, useEffect } from "react";
import { useHardwareStore } from "@/stores/hardwareStore";
import { useSessionStore } from "@/stores/sessionStore";
import {
  computeHardwareChecks,
  isHardwareReady,
} from "@/lib/hardware-checks";
import type { HardwareCheck, CheckCategory } from "@/lib/hardware-checks";
import { getActiveCameraRoles, cameraRoleDisplayName } from "@/lib/tauri";
import type { TaskResponse } from "@/lib/tauri";
import { CameraPreviewThumbnail } from "@/components/camera-preview-thumbnail";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  CheckCircle,
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Zap,
  RefreshCw,
  Settings,
  Loader2,
} from "lucide-react";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface RobotConfig {
  robot_type?: string;
  arm_platform?: string;
  camera_preset?: string;
  cameras?: { name: string }[];
  arm_dof?: number;
}

interface TaskHardwareSetupProps {
  task: TaskResponse;
  onHardwareReady: (ready: boolean) => void;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function groupByCategory(checks: HardwareCheck[]) {
  const groups: Record<CheckCategory, HardwareCheck[]> = {
    can: [],
    config: [],
    camera: [],
    health: [],
  };
  for (const check of checks) {
    groups[check.category].push(check);
  }
  return groups;
}

function categoryHasErrors(checks: HardwareCheck[]) {
  return checks.some((c) => c.severity === "error");
}

function categoryHasIssues(checks: HardwareCheck[]) {
  return checks.some((c) => c.severity !== "ok");
}

// ---------------------------------------------------------------------------
// Sub-sections
// ---------------------------------------------------------------------------

function CanSection({
  profile,
}: {
  profile: NonNullable<ReturnType<typeof useHardwareStore.getState>["profile"]>;
}) {
  const enablingCan = useHardwareStore((s) => s.enablingCan);
  const enableCanBatch = useHardwareStore((s) => s.enableCanBatch);
  const canInterfaces = profile.can_interfaces ?? [];
  const hasDown = canInterfaces.some((i) => i.state !== "up");

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <p className="text-xs font-medium text-foreground">CAN Interfaces</p>
        {hasDown && (
          <button
            type="button"
            onClick={() => enableCanBatch()}
            disabled={enablingCan !== null}
            className="inline-flex items-center gap-1 text-[11px] text-blue-500 hover:text-blue-400 transition-colors disabled:opacity-50"
          >
            {enablingCan === "batch" ? (
              <Loader2 className="size-3 animate-spin" />
            ) : (
              <Zap className="size-3" />
            )}
            Enable All
          </button>
        )}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {canInterfaces.map((iface) => (
          <div key={iface.name} className="flex items-center gap-1.5 text-xs">
            <span
              className={`size-2 rounded-full ${
                iface.state === "up" ? "bg-emerald-500" : "bg-destructive"
              }`}
            />
            <span className="font-mono text-[11px]">{iface.name}</span>
            <span className="text-muted-foreground text-[10px]">
              {iface.state}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function CameraSection({
  task,
  profile,
}: {
  task: TaskResponse;
  profile: NonNullable<ReturnType<typeof useHardwareStore.getState>["profile"]>;
}) {
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const isRunning = sessionStatus === "running";
  const setCameraAssignment = useHardwareStore((s) => s.setCameraAssignment);

  const config = task.robot_config as RobotConfig | undefined;
  const taskCameraNames = config?.cameras?.map((c) => c.name) ?? null;

  const cameraRoles = useMemo(
    () =>
      getActiveCameraRoles(
        profile.inferred_robot_type ?? null,
        taskCameraNames,
      ),
    [profile.inferred_robot_type, taskCameraNames],
  );

  // Sort cameras by stable device_id so list order is deterministic across
  // reboots — /dev/videoN indices change after USB re-enumeration but
  // device_ids (serial:X or port:X) do not.
  const cameras = useMemo(
    () => [...(profile.cameras ?? [])].sort((a, b) => a.device_id.localeCompare(b.device_id)),
    [profile.cameras],
  );
  const assignments = profile.camera_assignments ?? {};

  // Set of connected camera device IDs
  const connectedDeviceIds = useMemo(
    () => new Set(cameras.filter((c) => c.grab_test_passed).map((c) => c.device_id)),
    [cameras],
  );

  // Reverse map: device_id -> role (only for active roles with connected cameras)
  const deviceToRole = useMemo(() => {
    const map: Record<string, string> = {};
    for (const [role, deviceId] of Object.entries(assignments)) {
      if (cameraRoles.includes(role) && connectedDeviceIds.has(deviceId)) {
        map[deviceId] = role;
      }
    }
    return map;
  }, [assignments, cameraRoles, connectedDeviceIds]);

  const assignedRoles = useMemo(
    () => new Set(Object.values(deviceToRole)),
    [deviceToRole],
  );

  const unassignedRoles = useMemo(
    () => cameraRoles.filter((r) => !assignedRoles.has(r)),
    [cameraRoles, assignedRoles],
  );

  const handleRoleChange = async (deviceId: string, value: string) => {
    await setCameraAssignment(deviceId, value === "__none__" ? null : value);
  };

  if (cameras.length === 0) return null;

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <p className="text-xs font-medium text-foreground">
          Cameras — {assignedRoles.size} of {cameraRoles.length} roles assigned
        </p>
      </div>
      <div className="space-y-2.5">
        {cameras.map((cam) => {
          const role = deviceToRole[cam.device_id] ?? null;

          return (
            <div key={cam.device_id} className="flex items-start gap-3">
              {/* Camera info + role select */}
              <div className="flex-1 min-w-0 space-y-1">
                <div className="flex items-center gap-1.5">
                  <span
                    className={`size-2 rounded-full shrink-0 ${
                      role ? "bg-emerald-500" : "bg-muted-foreground/30"
                    }`}
                  />
                  <span className="text-[11px] font-medium truncate" title={cam.device_path}>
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
              {/* Thumbnail preview */}
              <div className="w-[120px] shrink-0">
                <CameraPreviewThumbnail devicePath={cam.grab_test_passed ? cam.device_path : null} role={role ?? cam.device_id} />
              </div>
            </div>
          );
        })}
      </div>
      {/* Unassigned roles warning */}
      {unassignedRoles.length > 0 && (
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

function ConfigSection({ checks }: { checks: HardwareCheck[] }) {
  const navigate = useSessionStore((s) => s.navigate);
  const scanning = useHardwareStore((s) => s.scanning);
  const quickSetup = useHardwareStore((s) => s.quickSetup);
  const scan = useHardwareStore((s) => s.scan);

  return (
    <div className="space-y-2">
      <p className="text-xs font-medium text-foreground">Configuration</p>
      {checks.map((check, i) => (
        <div
          key={`${check.label}-${i}`}
          className="flex items-center gap-2 text-xs"
        >
          {check.severity === "ok" ? (
            <CheckCircle className="size-3 text-emerald-500 shrink-0" />
          ) : (
            <AlertTriangle className="size-3 text-amber-500 shrink-0" />
          )}
          <span className="text-muted-foreground">{check.label}</span>
          {check.detail && (
            <span className="text-[11px] text-muted-foreground ml-auto font-mono truncate max-w-[160px]">
              {check.detail}
            </span>
          )}
        </div>
      ))}
      <div className="flex gap-2 mt-1">
        {checks.some((c) => c.fixAction === "quick_setup") && (
          <button
            type="button"
            onClick={() => quickSetup()}
            disabled={scanning}
            className="inline-flex items-center gap-1 text-[10px] text-blue-500 hover:text-blue-400 transition-colors disabled:opacity-50"
          >
            {scanning ? (
              <Loader2 className="size-2.5 animate-spin" />
            ) : (
              <Zap className="size-2.5" />
            )}
            Quick Setup
          </button>
        )}
        {checks.some((c) => c.fixAction === "rescan") && (
          <button
            type="button"
            onClick={() => scan()}
            disabled={scanning}
            className="inline-flex items-center gap-1 text-[10px] text-blue-500 hover:text-blue-400 transition-colors disabled:opacity-50"
          >
            {scanning ? (
              <Loader2 className="size-2.5 animate-spin" />
            ) : (
              <RefreshCw className="size-2.5" />
            )}
            Rescan
          </button>
        )}
        {checks.some((c) => c.fixAction === "navigate_settings") && (
          <button
            type="button"
            onClick={() => navigate("settings")}
            className="inline-flex items-center gap-1 text-[10px] text-muted-foreground hover:text-foreground transition-colors"
          >
            <Settings className="size-2.5" />
            Settings
          </button>
        )}
      </div>
    </div>
  );
}

function WarningsSection({ checks }: { checks: HardwareCheck[] }) {
  const [open, setOpen] = useState(false);
  const navigate = useSessionStore((s) => s.navigate);

  const warningCount = checks.filter((c) => c.severity !== "ok").length;
  if (warningCount === 0) return null;

  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="flex items-center gap-1.5 text-xs text-amber-500 hover:text-amber-400 transition-colors w-full"
      >
        {open ? (
          <ChevronDown className="size-3 shrink-0" />
        ) : (
          <ChevronRight className="size-3 shrink-0" />
        )}
        <span>
          {warningCount} warning{warningCount !== 1 ? "s" : ""} (motor health)
        </span>
      </button>
      {open && (
        <div className="mt-2 space-y-1.5 pl-4">
          {checks
            .filter((c) => c.severity !== "ok")
            .map((check, i) => (
              <div
                key={`${check.label}-${i}`}
                className="flex items-center gap-2 text-xs"
              >
                <AlertTriangle className="size-3 text-amber-500 shrink-0" />
                <span className="text-muted-foreground">{check.label}</span>
                {check.detail && (
                  <span className="text-[11px] text-muted-foreground ml-auto font-mono truncate max-w-[160px]">
                    {check.detail}
                  </span>
                )}
              </div>
            ))}
          <button
            type="button"
            onClick={() => navigate("settings")}
            className="inline-flex items-center gap-1 text-[10px] text-muted-foreground hover:text-foreground transition-colors mt-1"
          >
            <Settings className="size-2.5" />
            Settings
          </button>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function TaskHardwareSetup({
  task,
  onHardwareReady,
}: TaskHardwareSetupProps) {
  const profile = useHardwareStore((s) => s.profile);
  const canDiagnostics = useHardwareStore((s) => s.canDiagnostics);
  const validateCameraAssignments = useHardwareStore(
    (s) => s.validateCameraAssignments,
  );
  const navigate = useSessionStore((s) => s.navigate);

  const [staleCameraRoles, setStaleCameraRoles] = useState<string[]>([]);

  // Validate camera assignments on mount and when profile changes
  useEffect(() => {
    validateCameraAssignments().then(setStaleCameraRoles);
  }, [validateCameraAssignments, profile]);

  const checks = useMemo(
    () =>
      computeHardwareChecks(
        profile,
        task.robot_config,
        canDiagnostics,
        staleCameraRoles,
      ),
    [profile, task.robot_config, canDiagnostics, staleCameraRoles],
  );

  const ready = isHardwareReady(checks);

  // Report readiness to parent
  useEffect(() => {
    onHardwareReady(ready);
  }, [ready, onHardwareReady]);

  const groups = groupByCategory(checks);

  // Summary counts for ready banner
  const canInterfaces = profile?.can_interfaces ?? [];
  const canUp = canInterfaces.filter((i) => i.state === "up").length;
  const assignments = profile?.camera_assignments ?? {};
  const config = task.robot_config as RobotConfig | undefined;
  const taskCameraNames = config?.cameras?.map((c) => c.name) ?? null;
  const cameraRoles = getActiveCameraRoles(
    profile?.inferred_robot_type ?? null,
    taskCameraNames,
  );
  const camerasAssigned = cameraRoles.filter((r) => assignments[r]).length;

  // Count total errors needing attention
  const errorCount = checks.filter((c) => c.severity === "error").length;

  // --- Ready banner ---
  if (ready) {
    const canSummary =
      canInterfaces.length > 0 ? `${canUp} CAN up` : null;
    const camSummary =
      cameraRoles.length > 0
        ? `${camerasAssigned} camera${camerasAssigned !== 1 ? "s" : ""} assigned`
        : null;
    const summaryParts = [canSummary, camSummary].filter(Boolean);

    // Even when ready, show non-blocking warnings if present
    const healthWarnings = groups.health.filter((c) => c.severity !== "ok");

    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border px-4 py-2.5">
          <div className="flex items-center gap-2">
            <CheckCircle className="size-4 text-emerald-500" />
            <span className="text-sm font-medium text-emerald-600 dark:text-emerald-400">
              Hardware Ready
            </span>
            {summaryParts.length > 0 && (
              <span className="text-[11px] text-muted-foreground ml-1">
                {summaryParts.join(" · ")}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={() => navigate("settings")}
            className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
          >
            <Settings className="size-3" />
            Advanced
          </button>
        </div>
        {healthWarnings.length > 0 && (
          <WarningsSection checks={groups.health} />
        )}
      </div>
    );
  }

  // --- Issues to fix ---
  const showCan = groups.can.length > 0 && categoryHasErrors(groups.can);
  const showCamera =
    groups.camera.length > 0 && categoryHasIssues(groups.camera);
  const showConfig =
    groups.config.length > 0 && categoryHasIssues(groups.config);
  const showHealth =
    groups.health.length > 0 && categoryHasIssues(groups.health);

  return (
    <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <AlertTriangle className="size-4 text-amber-500" />
          <span className="text-sm font-medium">
            {errorCount} item{errorCount !== 1 ? "s" : ""} need
            {errorCount === 1 ? "s" : ""} attention
          </span>
        </div>
        <button
          type="button"
          onClick={() => navigate("settings")}
          className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
        >
          <Settings className="size-3" />
          Advanced
        </button>
      </div>

      {/* CAN section */}
      {showCan && profile && (
        <>
          <div className="border-t border-border" />
          <CanSection profile={profile} />
        </>
      )}

      {/* Camera section */}
      {showCamera && profile && (
        <>
          <div className="border-t border-border" />
          <CameraSection task={task} profile={profile} />
        </>
      )}

      {/* Config section */}
      {showConfig && (
        <>
          <div className="border-t border-border" />
          <ConfigSection checks={groups.config} />
        </>
      )}

      {/* Health warnings (collapsible) */}
      {showHealth && (
        <>
          <div className="border-t border-border" />
          <WarningsSection checks={groups.health} />
        </>
      )}
    </div>
  );
}
