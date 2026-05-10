/**
 * Hardware setup page -- CAN interface management and camera role assignment.
 *
 * Layout: Single page with two collapsible sections (CAN, Cameras).
 * Accessible from the sidebar nav and as a required gate before recording.
 *
 * CAN section: Green/red status per interface, "Enable" button, expandable
 * technical details (name, bitrate, state).
 *
 * Camera section: Role-based dropdowns populated from task requirements or
 * fallback defaults. Two-column layout (config left, aspect-video preview
 * right) streaming ~10fps via Tauri events. Double-assignment prevented.
 */

import { useEffect, useState, useCallback, useMemo } from "react";
import { useHardwareStore, computeSetupComplete } from "@/stores/hardwareStore";
import { useTaskStore } from "@/stores/taskStore";
import { commands, DEFAULT_CAMERA_ROLES, FALLBACK_CAMERA_ROLES, cameraRoleDisplayName } from "@/lib/tauri";
import type { CameraSettings } from "@/lib/tauri";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  Loader2,
  RefreshCw,
  ArrowLeft,
  AlertCircle,
  Check,
  Download,
  Upload,
  CheckCircle2,
  Zap,
  RotateCw,
} from "lucide-react";
import {
  ArmPlatformPicker,
  CanInterfaceRow,
  CameraRoleRow,
  CollapsibleSection,
  DEFAULT_BITRATE,
} from "@/components/hardware";
import { HardwareWizard } from "@/components/hardware-wizard";

// ---------------------------------------------------------------------------
// HardwareSetup -- main page component
// ---------------------------------------------------------------------------

export function HardwareSetup({
  onBack,
  onComplete,
}: {
  onBack?: () => void;
  onComplete?: () => void;
}) {
  const profile = useHardwareStore((s) => s.profile);
  const scanning = useHardwareStore((s) => s.scanning);
  const error = useHardwareStore((s) => s.error);
  const enablingCan = useHardwareStore((s) => s.enablingCan);
  const canError = useHardwareStore((s) => s.canError);
  const installingUdev = useHardwareStore((s) => s.installingUdev);
  const udevInstalled = useHardwareStore((s) => s.udevInstalled);
  const syncing = useHardwareStore((s) => s.syncing);
  const hotplugWarnings = useHardwareStore((s) => s.hotplugWarnings);
  const hasUnsavedChanges = useHardwareStore((s) => s.hasUnsavedChanges);

  const diagnosingCan = useHardwareStore((s) => s.diagnosingCan);
  const canDiagnostics = useHardwareStore((s) => s.canDiagnostics);

  const batchEnableResults = useHardwareStore((s) => s.batchEnableResults);
  const resettingUsb = useHardwareStore((s) => s.resettingUsb);

  const loadProfile = useHardwareStore((s) => s.loadProfile);
  const scan = useHardwareStore((s) => s.scan);
  const diagnoseCan = useHardwareStore((s) => s.diagnoseCan);
  const enableCan = useHardwareStore((s) => s.enableCan);
  const enableCanBatch = useHardwareStore((s) => s.enableCanBatch);
  const resetCanUsb = useHardwareStore((s) => s.resetCanUsb);
  const setCameraAssignment = useHardwareStore((s) => s.setCameraAssignment);
  const saveCameraSettings = useHardwareStore((s) => s.saveCameraSettings);
  const installUdevRules = useHardwareStore((s) => s.installUdevRules);
  const syncToApi = useHardwareStore((s) => s.syncToApi);
  const confirmArmType = useHardwareStore((s) => s.confirmArmType);
  const setArmPlatform = useHardwareStore((s) => s.setArmPlatform);
  const completeSetup = useHardwareStore((s) => s.completeSetup);
  const markUnsavedChanges = useHardwareStore((s) => s.markUnsavedChanges);

  const taskContext = useTaskStore((s) => s.taskContext);

  const [syncSuccess, setSyncSuccess] = useState(false);
  const [completing, setCompleting] = useState(false);

  // Load persisted profile immediately so the UI has data while the scan
  // runs, then scan hardware. Scanning on every mount ensures fresh camera
  // discovery each time the user navigates to the page, avoiding stale
  // EBUSY errors from leftover V4L2 handles. The scanning dependency in
  // CameraPreviewThumbnail automatically starts previews once the scan
  // completes, so cameras appear live without an extra step.
  useEffect(() => {
    loadProfile().then(() => scan());
  }, [loadProfile, scan]);

  // Stop all camera previews on unmount
  useEffect(() => {
    return () => {
      commands.stopAllCameraPreviews().catch(() => {});
    };
  }, []);

  // Determine camera roles (memoized on stable deps)
  const taskCameras = taskContext?.cameras;
  const inferredRobotType = profile?.inferred_robot_type ?? null;
  const cameraAssignmentKeys = profile?.camera_assignments
    ? Object.keys(profile.camera_assignments).join(",")
    : "";

  const roles = useMemo((): string[] => {
    // If task is selected and provides camera list, use it
    if (taskCameras && taskCameras.length > 0) {
      return taskCameras;
    }

    // Fallback to defaults based on inferred robot type
    return DEFAULT_CAMERA_ROLES[inferredRobotType ?? ""] ?? FALLBACK_CAMERA_ROLES;
  }, [taskCameras, inferredRobotType]);

  // Sort cameras by stable device_id so list order is deterministic across
  // reboots — /dev/videoN indices shuffle after USB re-enumeration.
  const cameras = useMemo(
    () => [...(profile?.cameras ?? [])].sort((a, b) => a.device_id.localeCompare(b.device_id)),
    [profile?.cameras],
  );
  const canInterfaces = profile?.can_interfaces ?? [];
  const assignments = profile?.camera_assignments ?? {};
  const cameraSettingsMap = profile?.camera_settings ?? {};

  // Set of connected camera device IDs for validation
  const connectedDeviceIds = useMemo(
    () => new Set(cameras.filter((c) => c.grab_test_passed).map((c) => c.device_id)),
    [cameras],
  );

  // Reverse map: device_id -> role (only for active roles with connected cameras)
  const deviceToRole = useMemo(() => {
    const map: Record<string, string> = {};
    for (const [role, deviceId] of Object.entries(assignments)) {
      if (roles.includes(role) && connectedDeviceIds.has(deviceId)) {
        map[deviceId] = role;
      }
    }
    return map;
  }, [roles, assignments, connectedDeviceIds]);

  // Set of roles already assigned (for disabling in other dropdowns)
  const assignedRoles = useMemo(
    () => new Set(Object.values(deviceToRole)),
    [deviceToRole],
  );

  // Count unassigned roles (memoized) — role is "unassigned" if no assignment
  // exists OR the assigned device is no longer connected
  const unassignedRoles = useMemo(
    () => roles.filter((r) => !assignments[r] || !connectedDeviceIds.has(assignments[r])),
    [roles, assignments, connectedDeviceIds],
  );

  // Check if camera assignments exist (for enabling Install Stable Names)
  const hasAssignments = cameraAssignmentKeys.length > 0;

  // Compute setup completeness and missing items (memoized)
  const isSetupComplete = useMemo(
    () => (profile ? computeSetupComplete(profile, roles) : false),
    [profile, roles],
  );

  const missingItems = useMemo(() => {
    const items: string[] = [];
    if (profile) {
      const canHasUp = canInterfaces.some((i) => i.state === "up");
      if (canInterfaces.length > 0 && !canHasUp) {
        items.push("Enable at least one CAN interface");
      }
      if (canInterfaces.length > 0 && !profile.arm_type_confirmed && canInterfaces.length > 2) {
        items.push("Confirm arm type");
      }
      if (unassignedRoles.length > 0) {
        items.push(`Assign cameras: ${unassignedRoles.join(", ")}`);
      }
    }
    return items;
  }, [profile, canInterfaces, unassignedRoles]);

  // Count down CAN interfaces for batch enable
  const canDownCount = canInterfaces.filter((i) => i.state !== "up").length;

  const handleSyncToApi = async () => {
    setSyncSuccess(false);
    await syncToApi();
    if (!useHardwareStore.getState().error) {
      setSyncSuccess(true);
      setTimeout(() => setSyncSuccess(false), 3000);
    }
  };

  const handleCompleteSetup = async () => {
    setCompleting(true);
    try {
      await completeSetup();
      if (!useHardwareStore.getState().error && onComplete) {
        onComplete();
      }
    } finally {
      setCompleting(false);
    }
  };

  const handleRoleChange = useCallback(
    async (deviceId: string, newRole: string | null) => {
      await setCameraAssignment(deviceId, newRole);
      if (profile?.setup_complete) {
        markUnsavedChanges();
      }
    },
    [setCameraAssignment, markUnsavedChanges, profile?.setup_complete],
  );

  const handleSaveCameraSettings = useCallback(
    (deviceId: string, settings: CameraSettings) => {
      saveCameraSettings(deviceId, settings);
      if (profile?.setup_complete) {
        markUnsavedChanges();
      }
    },
    [saveCameraSettings, markUnsavedChanges, profile?.setup_complete],
  );

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-4 border-b border-border">
        <div className="flex items-center gap-3">
          {onBack && (
            <Button
              variant="ghost"
              size="sm"
              className="h-8 w-8 p-0"
              onClick={onBack}
            >
              <ArrowLeft className="size-4" />
            </Button>
          )}
          <div>
            <h2 className="font-serif text-lg font-medium tracking-tight">
              Hardware Setup
            </h2>
            {profile?.last_scan && (
              <p className="text-[11px] text-muted-foreground">
                Last scan:{" "}
                {new Date(profile.last_scan).toLocaleString()}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="h-8 text-[12px]"
            onClick={() => scan()}
            disabled={scanning}
          >
            {scanning ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Scanning...
              </>
            ) : (
              <>
                <RefreshCw className="size-3.5" />
                Rescan
              </>
            )}
          </Button>
        </div>
      </div>

      {/* Unsaved changes banner */}
      {hasUnsavedChanges && profile?.setup_complete && (
        <Alert variant="info" className="mx-6 mt-4">
          <AlertDescription>
            Hardware configuration changed. Restart Dora session to apply changes.
          </AlertDescription>
        </Alert>
      )}

      {/* Setup completion indicator */}
      {profile && (
        isSetupComplete ? (
          <Alert variant="success" className="mx-6 mt-4">
            <AlertDescription className="font-medium">Hardware setup complete</AlertDescription>
          </Alert>
        ) : (
          <Alert variant="warning" className="mx-6 mt-4">
            <AlertDescription>
              <span className="font-medium">Setup incomplete: </span>
              {missingItems.join(" | ")}
            </AlertDescription>
          </Alert>
        )
      )}

      {/* Global error */}
      {error && (
        <Alert variant="error" className="mx-6 mt-4">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {/* Content */}
      <div className="flex-1 overflow-y-auto p-6 space-y-4">
        {/* Setup Wizard -- top of page, always visible */}
        <HardwareWizard taskCameraRoles={taskCameras && taskCameras.length > 0 ? taskCameras : undefined} />

        {/* CAN Interfaces Section */}
        <CollapsibleSection
          title="CAN Interfaces"
          count={canInterfaces.length}
          headerRight={
            <div className="flex items-center gap-1.5">
              {canDownCount >= 2 && (
                <Button
                  variant="outline"
                  size="sm"
                  className="h-7 text-[11px]"
                  onClick={() => enableCanBatch()}
                  disabled={enablingCan !== null || resettingUsb}
                >
                  {enablingCan === "batch" ? (
                    <>
                      <Loader2 className="size-3 animate-spin" />
                      Enabling All...
                    </>
                  ) : (
                    <>
                      <Zap className="size-3" />
                      Enable All ({canDownCount})
                    </>
                  )}
                </Button>
              )}
              <Button
                variant="outline"
                size="sm"
                className="h-7 text-[11px]"
                onClick={() => resetCanUsb()}
                disabled={resettingUsb || enablingCan !== null}
                title="Reset USB-CAN adapters (simulates unplug/replug)"
              >
                {resettingUsb ? (
                  <>
                    <Loader2 className="size-3 animate-spin" />
                    Resetting USB...
                  </>
                ) : (
                  <>
                    <RotateCw className="size-3" />
                    Reset USB
                  </>
                )}
              </Button>
            </div>
          }
        >
          {canInterfaces.length === 0 ? (
            <div className="space-y-2">
              <p className="text-[13px] text-muted-foreground">
                No CAN interfaces detected. Connect robot arms and rescan, or try resetting USB if arms are already connected.
              </p>
              {(profile?.arm_identifications?.length ?? 0) > 0 && (
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8 text-[12px]"
                  onClick={() => resetCanUsb()}
                  disabled={resettingUsb}
                >
                  {resettingUsb ? (
                    <>
                      <Loader2 className="size-3.5 animate-spin" />
                      Resetting USB-CAN adapters...
                    </>
                  ) : (
                    <>
                      <RotateCw className="size-3.5" />
                      Reset USB (recover {profile!.arm_identifications.length} adapter{profile!.arm_identifications.length > 1 ? "s" : ""})
                    </>
                  )}
                </Button>
              )}
            </div>
          ) : (
            <div className="space-y-3">
              {/* Batch enable results */}
              {batchEnableResults && (
                <div className="rounded-lg border border-border bg-surface/50 p-3 space-y-1">
                  {batchEnableResults.map(([name, err]) => (
                    <div key={name} className="flex items-center gap-2 text-[12px]">
                      {err ? (
                        <>
                          <AlertCircle className="size-3 text-destructive shrink-0" />
                          <span className="font-mono">{name}</span>
                          <span className="text-destructive">{err}</span>
                        </>
                      ) : (
                        <>
                          <Check className="size-3 text-green-600 shrink-0" />
                          <span className="font-mono">{name}</span>
                          <span className="text-green-600">Enabled</span>
                        </>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {canInterfaces.map((iface) => (
                <CanInterfaceRow
                  key={iface.name}
                  iface={iface}
                  isEnabling={enablingCan === iface.name}
                  isDiagnosing={!!diagnosingCan[iface.name]}
                  diagnostics={canDiagnostics[iface.name] ?? null}
                  error={canError[iface.name]}
                  onEnable={() => enableCan(iface.name, DEFAULT_BITRATE)}
                  onDiagnose={() => diagnoseCan(iface.name)}
                  roleOverride={profile?.can_role_overrides?.[iface.name]}
                  onRoleOverride={async (role) => {
                    try {
                      const updated = await commands.setCanRoleOverride(iface.name, role);
                      useHardwareStore.setState({ profile: updated });
                    } catch (err) {
                      console.error("Failed to set role override:", err);
                    }
                  }}
                />
              ))}

              {/* Auto-detect arm type info */}
              {profile?.inferred_robot_type ? (
                <div className="rounded-lg border border-border bg-surface/50 p-3 mt-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="text-[13px] font-medium">
                        Detected:{" "}
                        <span className="capitalize">
                          {profile.inferred_robot_type.replace("_", " ")}
                        </span>
                      </p>
                      {canInterfaces.length === 2 && (
                        <p className="text-[11px] text-muted-foreground mt-0.5">
                          Single arm ({canInterfaces[0]?.name}=follower,{" "}
                          {canInterfaces[1]?.name}=leader)
                        </p>
                      )}
                      {canInterfaces.length >= 4 && (
                        <p className="text-[11px] text-muted-foreground mt-0.5">
                          Bimanual ({canInterfaces[0]?.name}=left follower,{" "}
                          {canInterfaces[1]?.name}=left leader,{" "}
                          {canInterfaces[2]?.name}=right follower,{" "}
                          {canInterfaces[3]?.name}=right leader)
                        </p>
                      )}
                    </div>
                    {!profile.arm_type_confirmed && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 text-[11px]"
                        onClick={confirmArmType}
                      >
                        <Check className="size-3" />
                        Confirm
                      </Button>
                    )}
                    {profile.arm_type_confirmed && (
                      <span className="flex items-center gap-1 text-[11px] text-green-600">
                        <Check className="size-3" />
                        Confirmed
                      </span>
                    )}
                  </div>
                </div>
              ) : canInterfaces.length > 0 && (canInterfaces.length === 1 || canInterfaces.length === 3) ? (
                <Alert variant="warning" className="mt-3">
                  <AlertDescription>
                    Incomplete arm pair — expected 2 or 4 CAN interfaces, found {canInterfaces.length}
                  </AlertDescription>
                </Alert>
              ) : null}

              {/* Arm Platform selector */}
              {canInterfaces.length >= 2 && (
                <div className="mt-3 space-y-1.5">
                  <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                    Arm Platform
                  </label>
                  <ArmPlatformPicker
                    value={profile?.arm_platform ?? null}
                    onChange={(v) => setArmPlatform(v)}
                  />
                  {/* Auto-suggest hint when DM motors detected */}
                  {!profile?.arm_platform &&
                    Object.values(canDiagnostics).some((d) =>
                      d.motors.some((m) => m.motor_type === "DM4340" || m.motor_type === "DM4310")
                    ) && (
                    <p className="text-[11px] text-blue-500 dark:text-blue-400">
                      DM4340/DM4310 motors detected — this looks like a YAM arm.
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </CollapsibleSection>

        {/* Cameras Section */}
        <CollapsibleSection title="Cameras" count={cameras.length}>
          {cameras.length === 0 ? (
            <p className="text-[13px] text-muted-foreground">
              No cameras detected. Connect USB cameras and rescan.
            </p>
          ) : (
            <div className="space-y-4">
              {/* Info note about task-based roles */}
              {!taskContext && (
                <p className="text-[11px] text-muted-foreground bg-surface/50 rounded-lg px-3 py-2">
                  Assign a task for precise camera requirements. Showing default
                  roles for{" "}
                  {profile?.inferred_robot_type?.replace("_", " ") ?? "unknown"}{" "}
                  configuration.
                </p>
              )}

              {/* Camera-first grid */}
              <div className="grid grid-cols-2 gap-3">
                {cameras.map((cam) => {
                  const role = deviceToRole[cam.device_id] ?? null;
                  // Find hotplug warning for this camera's assigned role
                  const warning = role ? hotplugWarnings[role] : undefined;
                  return (
                    <CameraRoleRow
                      key={cam.device_id}
                      camera={cam}
                      assignedRole={role}
                      availableRoles={roles}
                      assignedRoles={assignedRoles}
                      cameraSettings={cameraSettingsMap}
                      hotplugWarning={warning}
                      onRoleChange={handleRoleChange}
                      onSaveSettings={handleSaveCameraSettings}
                    />
                  );
                })}
              </div>

              {/* Warning for unassigned roles */}
              {unassignedRoles.length > 0 && cameras.length > 0 && (
                <Alert variant="warning">
                  <AlertDescription>
                    Unassigned: {unassignedRoles.map((r) => cameraRoleDisplayName(r)).join(", ")}
                  </AlertDescription>
                </Alert>
              )}
            </div>
          )}
        </CollapsibleSection>
      </div>

      {/* Bottom action bar */}
      <div className="flex items-center justify-between px-6 py-4 border-t border-border bg-card">
        <div className="flex items-center gap-3">
          {/* Install Stable Names */}
          <Button
            variant="outline"
            size="sm"
            className="h-8 text-[12px]"
            onClick={installUdevRules}
            disabled={installingUdev || !hasAssignments}
          >
            {installingUdev ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Installing...
              </>
            ) : (
              <>
                <Download className="size-3.5" />
                Install Stable Names
              </>
            )}
          </Button>
          {udevInstalled && (
            <span className="flex items-center gap-1 text-[11px] text-green-600">
              <Check className="size-3" />
              Stable names: Installed
            </span>
          )}
          {!udevInstalled && !installingUdev && (
            <span className="text-[11px] text-muted-foreground">
              Stable names: Not installed
            </span>
          )}
        </div>

        <div className="flex items-center gap-3">
          {/* Save & Apply */}
          <Button
            variant="outline"
            size="sm"
            className="h-8 text-[12px]"
            onClick={handleSyncToApi}
            disabled={syncing}
          >
            {syncing && !completing ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Saving...
              </>
            ) : syncSuccess ? (
              <>
                <Check className="size-3.5" />
                Saved
              </>
            ) : (
              <>
                <Upload className="size-3.5" />
                Save & Apply
              </>
            )}
          </Button>

          {/* Complete Setup (for first-launch and sidebar) */}
          <Button
            variant="outline"
            size="sm"
            className="h-8 text-[12px]"
            onClick={handleCompleteSetup}
            disabled={completing || !isSetupComplete}
          >
            {completing ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Completing...
              </>
            ) : (
              <>
                <CheckCircle2 className="size-3.5" />
                Complete Setup
              </>
            )}
          </Button>
        </div>
      </div>
    </div>
  );
}
