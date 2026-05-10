/**
 * Shared hardware readiness check logic.
 *
 * Used by both the HardwareChecklist in TaskDetailPanel and the
 * recording gate to determine if hardware is ready for recording.
 */

import type { HardwareProfile, CanDiagnostics } from "@/lib/tauri";
import { getActiveCameraRoles } from "@/lib/tauri";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type CheckSeverity = "ok" | "warning" | "error";

export type CheckCategory = "can" | "config" | "camera" | "health";

export type FixAction =
  | "enable_all_can"
  | "quick_setup"
  | "rescan"
  | "assign_cameras"
  | "navigate_settings"
  | null;

export interface HardwareCheck {
  label: string;
  severity: CheckSeverity;
  detail?: string;
  fixAction: FixAction;
  category: CheckCategory;
}

interface RobotConfig {
  robot_type?: string;
  arm_platform?: string;
  camera_preset?: string;
  cameras?: { name: string }[];
  arm_dof?: number;
}

// ---------------------------------------------------------------------------
// Check computation
// ---------------------------------------------------------------------------

export function computeHardwareChecks(
  profile: HardwareProfile | null,
  robotConfig: unknown | null,
  canDiagnostics: Record<string, CanDiagnostics>,
  staleCameraRoles?: string[],
): HardwareCheck[] {
  const items: HardwareCheck[] = [];
  const config = robotConfig as RobotConfig | undefined;

  if (!profile) {
    items.push({
      label: "Hardware profile loaded",
      severity: "error",
      detail: "No profile — run a scan",
      fixAction: "rescan",
      category: "config",
    });
    return items;
  }

  // CAN check
  const canInterfaces = profile.can_interfaces ?? [];
  const canUp = canInterfaces.filter((i) => i.state === "up").length;
  const canDown = canInterfaces.filter((i) => i.state !== "up").length;
  if (canInterfaces.length > 0) {
    items.push({
      label: "CAN interfaces",
      severity: canUp > 0 ? "ok" : "error",
      detail: `${canUp}/${canInterfaces.length} up`,
      fixAction: canDown > 0 ? "enable_all_can" : null,
      category: "can",
    });
  }

  // Task requires arms but no CAN interfaces detected
  const taskNeedsArms = !!config?.robot_type && config.robot_type !== "camera_only";
  if (taskNeedsArms && canInterfaces.length === 0) {
    items.push({
      label: "CAN interfaces",
      severity: "error",
      detail: `Task requires ${config!.robot_type!.replace("_", " ")} but no CAN interfaces detected`,
      fixAction: "rescan",
      category: "can",
    });
  }

  // Robot type check
  if (config?.robot_type && profile.inferred_robot_type) {
    const match = config.robot_type === profile.inferred_robot_type;
    items.push({
      label: "Robot type",
      severity: match ? "ok" : "error",
      detail: match
        ? profile.inferred_robot_type.replace("_", " ")
        : `Need ${config.robot_type.replace("_", " ")}, have ${profile.inferred_robot_type.replace("_", " ")}`,
      fixAction: match ? null : "navigate_settings",
      category: "config",
    });
  }

  // Robot type needed but no robot detected (no CAN)
  if (config?.robot_type && !profile.inferred_robot_type && canInterfaces.length === 0) {
    items.push({
      label: "Robot type",
      severity: "error",
      detail: `Need ${config.robot_type.replace("_", " ")}, no robot detected`,
      fixAction: "quick_setup",
      category: "config",
    });
  }

  // Arm platform check
  if (config?.arm_platform && profile.arm_platform) {
    const match = config.arm_platform === profile.arm_platform;
    items.push({
      label: "Arm platform",
      severity: match ? "ok" : "error",
      detail: match ? profile.arm_platform : `Need ${config.arm_platform}, have ${profile.arm_platform}`,
      fixAction: match ? null : "navigate_settings",
      category: "config",
    });
  }

  // Arm roles identified check
  if (canInterfaces.length >= 2) {
    const allIdentified = canInterfaces.every((i) => i.device_role);
    items.push({
      label: "Arm roles identified",
      severity: allIdentified ? "ok" : "warning",
      detail: allIdentified
        ? canInterfaces.map((i) => `${i.name}: ${i.device_role}`).join(", ")
        : "Some CAN interfaces have no assigned role",
      fixAction: allIdentified ? null : "quick_setup",
      category: "config",
    });
  }

  // Motor health check (from diagnostics)
  const canWithDiagnostics = canInterfaces.filter((i) => {
    const diag = canDiagnostics[i.name] ?? i.diagnostics;
    return diag != null;
  });
  if (canWithDiagnostics.length > 0) {
    for (const iface of canWithDiagnostics) {
      const diag = canDiagnostics[iface.name] ?? iface.diagnostics;
      if (!diag) continue;
      const motorCount = diag.motors.filter((m) => m.responded).length;
      const armLabel = iface.arm_role === "left" ? "Left arm" : iface.arm_role === "right" ? "Right arm" : iface.name;
      const roleSuffix = diag.inferred_role ? ` (${diag.inferred_role})` : "";
      items.push({
        label: `${armLabel}${roleSuffix} motors`,
        severity: motorCount === 6 ? "ok" : motorCount > 0 ? "warning" : "error",
        detail: `${motorCount}/6 motors`,
        fixAction: motorCount < 6 ? "navigate_settings" : null,
        category: "health",
      });
    }
  }

  // CAN bus health check
  for (const iface of canInterfaces) {
    const diag = canDiagnostics[iface.name] ?? iface.diagnostics;
    if (!diag) continue;
    const busHealthy = diag.bus_state === "ERROR-ACTIVE";
    const highErrors = diag.tx_errors > 20 || diag.rx_errors > 20;
    if (!busHealthy || highErrors) {
      items.push({
        label: `${iface.name} bus health`,
        severity: diag.bus_state === "BUS-OFF" ? "error" : "warning",
        detail: `${diag.bus_state} (TX:${diag.tx_errors} RX:${diag.rx_errors})`,
        fixAction: "navigate_settings",
        category: "health",
      });
    }
  }

  // Diagnostic hints
  for (const iface of canInterfaces) {
    const diag = canDiagnostics[iface.name] ?? iface.diagnostics;
    if (!diag) continue;
    for (const hint of diag.diagnostic_hints) {
      if (hint.includes("detected")) continue;
      items.push({
        label: `${iface.name} hint`,
        severity: "warning",
        detail: hint,
        fixAction: null,
        category: "health",
      });
    }
  }

  // Stale camera assignments check
  if (staleCameraRoles && staleCameraRoles.length > 0) {
    items.push({
      label: "Stale camera assignments",
      severity: "error",
      detail: `Disconnected: ${staleCameraRoles.join(", ")}`,
      fixAction: "rescan",
      category: "camera",
    });
  }

  // Camera assignments check — filter to active roles and verify cameras are connected
  const allAssignments = profile.camera_assignments ?? {};
  const profileCameras = profile.cameras ?? [];
  const connectedDeviceIds = new Set(
    profileCameras.filter((c) => c.grab_test_passed).map((c) => c.device_id),
  );
  const taskCameras = config?.cameras?.map((c) => c.name) ?? null;
  const activeRoles = getActiveCameraRoles(profile.inferred_robot_type ?? null, taskCameras);
  // Only count assignments whose device_id is still connected
  const activeAssignments = Object.fromEntries(
    Object.entries(allAssignments).filter(
      ([role, deviceId]) => activeRoles.includes(role) && connectedDeviceIds.has(deviceId),
    ),
  );
  const requiredCameras = config?.cameras ?? [];
  if (requiredCameras.length > 0) {
    const assignedRoles = new Set(Object.keys(activeAssignments));
    const missing = requiredCameras.filter((c) => !assignedRoles.has(c.name));
    items.push({
      label: "Camera assignments",
      severity: missing.length === 0 ? "ok" : "error",
      detail: missing.length === 0
        ? `${requiredCameras.length}/${requiredCameras.length} assigned`
        : `Missing: ${missing.map((c) => c.name).join(", ")}`,
      fixAction: missing.length > 0 ? "assign_cameras" : null,
      category: "camera",
    });
  } else {
    const assignedCount = Object.keys(activeAssignments).length;
    items.push({
      label: "Camera assignments",
      severity: assignedCount > 0 ? "ok" : "error",
      detail: assignedCount > 0 ? `${assignedCount} assigned` : "No cameras assigned",
      fixAction: assignedCount === 0 ? "assign_cameras" : null,
      category: "camera",
    });
  }

  return items;
}

// ---------------------------------------------------------------------------
// Convenience helpers
// ---------------------------------------------------------------------------

/** Returns true if no checks have "error" severity. */
export function isHardwareReady(checks: HardwareCheck[]): boolean {
  return checks.length > 0 && !checks.some((c) => c.severity === "error");
}
