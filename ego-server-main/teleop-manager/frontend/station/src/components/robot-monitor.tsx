/**
 * Robot monitor panel — live motor telemetry dashboard.
 *
 * Shows per-joint temperatures (MOSFET + rotor) with color-coded badges,
 * motor error status, gripper clog alerts, and thermal shutdown banner.
 * Follows the GpuInfoPanel pattern: compact card for the session sidebar.
 */

import { Activity, AlertTriangle, Thermometer } from "lucide-react";
import { useDoraStore } from "@/stores/doraStore";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const TEMP_WARNING = 55;
const TEMP_CRITICAL = 70;

const MOTOR_LABELS = ["J1", "J2", "J3", "J4", "J5", "J6", "Grip"];
const MOTOR_MODELS = ["DM4340", "DM4340", "DM4340", "DM4310", "DM4310", "DM4310", "Gripper"];

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function getTempColor(temp: number): string {
  if (temp >= TEMP_CRITICAL) return "bg-destructive text-destructive-foreground";
  if (temp >= TEMP_WARNING) return "bg-yellow-500/20 text-yellow-600 dark:text-yellow-400";
  return "bg-emerald-500/20 text-emerald-600 dark:text-emerald-400";
}

function hasErrors(errorCodes: number[]): boolean {
  // Error code 0x1 (1) = no error in i2rt SDK
  return errorCodes.some((c) => c !== 0 && c !== 1);
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function RobotMonitor() {
  const motorHealth = useDoraStore((s) => s.motorHealth);
  const thermalShutdown = useDoraStore((s) => s.thermalShutdown);
  const connectionStatus = useDoraStore((s) => s.connectionStatus);

  const entries = Object.entries(motorHealth);
  const isConnected = connectionStatus === "connected";

  if (!isConnected) return null;

  return (
    <div className="backdrop-blur-sm bg-card rounded-lg border border-border p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center gap-2">
        <Activity className="size-4 text-muted-foreground" />
        <span className="text-sm font-medium">Motor Health</span>
      </div>

      {/* Thermal shutdown notice */}
      {thermalShutdown && (
        <div className="flex items-center gap-2 text-red-500 text-xs">
          <Thermometer className="size-3.5 shrink-0 animate-pulse" />
          <span>Motors disabled — cooling down</span>
        </div>
      )}

      {entries.length === 0 ? (
        <p className="text-xs text-muted-foreground">Waiting for motor telemetry...</p>
      ) : (
        entries.map(([role, health]) => (
          <div key={role} className="space-y-1.5">
            {/* Arm role label (only if multiple) */}
            {entries.length > 1 && (
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                {role.replace(/_/g, " ")}
              </p>
            )}

            {/* Temperature badges */}
            <div className="flex flex-wrap gap-1">
              {(health.temp_mos ?? []).map((temp: number, i: number) => {
                const label = MOTOR_LABELS[i] ?? `M${i + 1}`;
                const maxTemp = Math.max(temp, health.temp_rotor?.[i] ?? 0);
                return (
                  <div
                    key={i}
                    className={cn(
                      "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-mono",
                      getTempColor(maxTemp),
                    )}
                    title={`${label} (${MOTOR_MODELS[i] ?? "motor"}): MOSFET ${temp}C / Rotor ${health.temp_rotor?.[i] ?? 0}C`}
                  >
                    <Thermometer className="size-2.5" />
                    {label} {maxTemp}C
                  </div>
                );
              })}
            </div>

            {/* Error status */}
            {health.error_codes && hasErrors(health.error_codes) && (
              <div className="text-[11px] text-destructive flex items-center gap-1">
                <AlertTriangle className="size-3" />
                {health.error_codes.map((code: number, i: number) => {
                  if (code === 0 || code === 1) return null;
                  return (
                    <span key={i}>
                      {MOTOR_LABELS[i] ?? `M${i + 1}`}: {health.error_messages?.[i] ?? `error ${code}`}
                    </span>
                  );
                }).filter(Boolean)}
              </div>
            )}

            {/* Gripper clog alert */}
            {health.gripper_clogged && (
              <div className="text-[11px] text-yellow-600 dark:text-yellow-400 flex items-center gap-1">
                <AlertTriangle className="size-3" />
                Gripper Clogged
              </div>
            )}

            {/* All-normal indicator when no issues */}
            {health.error_codes && !hasErrors(health.error_codes) && !health.gripper_clogged && (health.max_temp ?? 0) < TEMP_WARNING && (
              <p className="text-[11px] text-muted-foreground">All motors nominal</p>
            )}
          </div>
        ))
      )}
    </div>
  );
}
