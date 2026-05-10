/**
 * Hardware compatibility checker — compares a task's robot_config
 * against the station's hardware profile.
 *
 * All checks are frontend-only. No network calls.
 */

import type { TaskResponse, HardwareProfile } from "@/lib/tauri";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface CompatResult {
  status: "compatible" | "partial" | "incompatible";
  issues: string[];
}

// ---------------------------------------------------------------------------
// robot_config shape (matches backend RobotConfig schema)
// ---------------------------------------------------------------------------

interface RobotConfig {
  schema_version?: number;
  robot_type?: "single_arm" | "bimanual";
  arm_platform?: string;
  camera_preset?: string;
  cameras?: { name: string }[];
  arm_dof?: number;
}

// ---------------------------------------------------------------------------
// Checker
// ---------------------------------------------------------------------------

export function checkTaskCompat(
  task: TaskResponse,
  profile: HardwareProfile | null,
): CompatResult {
  // No robot_config on task = compatible with anything
  if (!task.robot_config) {
    return { status: "compatible", issues: [] };
  }

  // No hardware profile = can't verify
  if (!profile) {
    return {
      status: "partial",
      issues: ["No hardware profile loaded — compatibility unknown"],
    };
  }

  const config = task.robot_config as RobotConfig;
  const issues: string[] = [];

  // 1. Robot type check
  if (config.robot_type && profile.inferred_robot_type) {
    if (config.robot_type !== profile.inferred_robot_type) {
      issues.push(
        `Requires ${formatRobotType(config.robot_type)}, station has ${formatRobotType(profile.inferred_robot_type)}`,
      );
    }
  }

  // 2. Arm platform check
  if (config.arm_platform && profile.arm_platform) {
    if (config.arm_platform !== profile.arm_platform) {
      issues.push(
        `Requires ${config.arm_platform} arms, station has ${profile.arm_platform}`,
      );
    }
  }

  // 3. Camera check — task cameras vs assigned roles with connected devices
  if (config.cameras && config.cameras.length > 0) {
    const connectedIds = new Set(
      (profile.cameras ?? []).filter((c) => c.grab_test_passed).map((c) => c.device_id),
    );
    const assignments = profile.camera_assignments ?? {};
    // Only count a role as assigned if the device is still connected
    const assignedRoles = new Set(
      Object.entries(assignments)
        .filter(([, deviceId]) => connectedIds.has(deviceId))
        .map(([role]) => role),
    );
    const missingCameras = config.cameras.filter(
      (cam) => !assignedRoles.has(cam.name),
    );
    if (missingCameras.length > 0) {
      const names = missingCameras.map((c) => c.name).join(", ");
      issues.push(`Missing camera${missingCameras.length > 1 ? "s" : ""}: ${names}`);
    }
  }

  // 4. Bimanual CAN check — bimanual needs >= 4 CAN (2 leaders + 2 followers)
  if (config.robot_type === "bimanual") {
    const canUp = profile.can_interfaces?.filter((i) => i.state === "up").length ?? 0;
    if (canUp < 4) {
      issues.push(`Bimanual requires ≥4 CAN interfaces up, station has ${canUp}`);
    }
  }

  if (issues.length === 0) {
    return { status: "compatible", issues: [] };
  }

  // Distinguish hard incompatibility (wrong robot type / arm platform) from partial
  const hasHardIncompat = issues.some(
    (i) => i.startsWith("Requires") && (i.includes("arms") || i.includes("station has")),
  );

  return {
    status: hasHardIncompat ? "incompatible" : "partial",
    issues,
  };
}

function formatRobotType(type: string): string {
  switch (type) {
    case "single_arm":
      return "single arm";
    case "bimanual":
      return "bimanual";
    default:
      return type;
  }
}
