/**
 * CAN interface card with status, diagnostics, and expandable details.
 * Extracted from hardware-setup.tsx.
 */

import { useState } from "react";
import type { CanDiagnostics } from "@/lib/tauri";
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
  ChevronDown,
  ChevronRight,
  AlertCircle,
  Activity,
  Cpu,
} from "lucide-react";
import { MotorGrid } from "./motor-grid";
import { DiagnosticHints } from "./diagnostic-hints";

export const DEFAULT_BITRATE = 1000000; // 1 Mbps -- from robot config per locked decision

export function CanInterfaceRow({
  iface,
  isEnabling,
  isDiagnosing,
  diagnostics,
  error,
  onEnable,
  onDiagnose,
  roleOverride,
  onRoleOverride,
}: {
  iface: { name: string; state: string; bitrate: number | null; arm_role: string | null; device_role: string | null; usb_port_path: string | null; diagnostics: CanDiagnostics | null };
  isEnabling: boolean;
  isDiagnosing: boolean;
  diagnostics: CanDiagnostics | null;
  error: string | undefined;
  onEnable: () => void;
  onDiagnose: () => void;
  roleOverride: string | undefined;
  onRoleOverride: (role: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const isUp = iface.state === "up";

  // Use diagnostics from store (latest probe) or from the interface itself (persisted)
  const diag = diagnostics ?? iface.diagnostics;
  const respondingMotors = diag?.motors.filter((m) => m.responded).length ?? 0;

  // Status: green (6/6), yellow (1-5/6), red (0/6 or down)
  const statusColor = !isUp
    ? "bg-red-500"
    : respondingMotors === 6 || !diag
      ? "bg-green-500"
      : respondingMotors > 0
        ? "bg-yellow-500"
        : "bg-red-500";

  const statusLabel = !isUp
    ? "Not Ready"
    : !diag
      ? "Ready"
      : respondingMotors === 6
        ? "Ready"
        : respondingMotors > 0
          ? `Partial (${respondingMotors}/6)`
          : "Not Ready";

  // Build a readable label like "Left Leader" or "Right Follower"
  const sideLabel = iface.arm_role && iface.arm_role !== "single"
    ? iface.arm_role.charAt(0).toUpperCase() + iface.arm_role.slice(1)
    : null;

  return (
    <div className="rounded-lg border border-border p-3">
      {/* Header row */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          {/* Status dot */}
          <div className={`w-2.5 h-2.5 rounded-full ${statusColor}`} />
          <div className="flex items-center gap-2">
            {/* Interface name */}
            <span className="text-[13px] font-mono font-medium">{iface.name}</span>

            {/* Status label */}
            <span className="text-[11px] text-muted-foreground">{statusLabel}</span>

            {/* Side + role badge pill */}
            {iface.device_role && (
              <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${
                iface.device_role === "leader"
                  ? "bg-blue-500/10 text-blue-700 border border-blue-500/20"
                  : "bg-purple-500/10 text-purple-700 border border-purple-500/20"
              }`}>
                {sideLabel ? `${sideLabel} ` : ""}{iface.device_role === "leader" ? "Leader" : "Follower"}
              </span>
            )}

            {/* Motor grid (6 dots) */}
            <MotorGrid diagnostics={diag} />

            {/* Encoder badge */}
            {diag?.has_encoder && (
              <span className="inline-flex items-center gap-1 rounded-full bg-cyan-500/10 text-cyan-700 border border-cyan-500/20 px-1.5 py-0.5 text-[10px] font-medium">
                <Cpu className="size-2.5" />
                Encoder
              </span>
            )}

            {/* Gripper badge */}
            {diag?.has_gripper_motor && (
              <span className="inline-flex items-center gap-1 rounded-full bg-orange-500/10 text-orange-700 border border-orange-500/20 px-1.5 py-0.5 text-[10px] font-medium">
                Gripper
              </span>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Diagnose button (only when up) */}
          {isUp && (
            <Button
              variant="outline"
              size="sm"
              className="h-7 text-[11px]"
              onClick={onDiagnose}
              disabled={isDiagnosing}
            >
              {isDiagnosing ? (
                <>
                  <Loader2 className="size-3 animate-spin" />
                  Probing...
                </>
              ) : (
                <>
                  <Activity className="size-3" />
                  Diagnose
                </>
              )}
            </Button>
          )}

          {/* Expand toggle for technical details */}
          <button
            type="button"
            className="p-1 rounded hover:bg-surface transition-colors"
            onClick={() => setExpanded(!expanded)}
            aria-label="Toggle details"
          >
            {expanded ? (
              <ChevronDown className="size-3.5 text-muted-foreground" />
            ) : (
              <ChevronRight className="size-3.5 text-muted-foreground" />
            )}
          </button>

          {/* Enable button (only when down) */}
          {!isUp && (
            <Button
              variant="outline"
              size="sm"
              className="h-7 text-[11px]"
              onClick={onEnable}
              disabled={isEnabling}
            >
              {isEnabling ? (
                <>
                  <Loader2 className="size-3 animate-spin" />
                  Enabling...
                </>
              ) : (
                "Enable"
              )}
            </Button>
          )}
        </div>
      </div>

      {/* Diagnostic hints (always visible when present) */}
      {diag && diag.diagnostic_hints.length > 0 && (
        <div className="mt-2">
          <DiagnosticHints hints={diag.diagnostic_hints} />
        </div>
      )}

      {/* Expandable technical details */}
      {expanded && (
        <div className="mt-2 pt-2 border-t border-border text-[12px] text-muted-foreground space-y-2">
          <div className="grid grid-cols-2 gap-x-4 gap-y-1">
            <div>
              <span className="font-medium">Interface:</span> {iface.name}
            </div>
            <div>
              <span className="font-medium">Bitrate:</span>{" "}
              {iface.bitrate ? `${iface.bitrate.toLocaleString()} bps` : "Unknown"}
            </div>
            <div>
              <span className="font-medium">State:</span> {iface.state}
            </div>
            {iface.usb_port_path && (
              <div>
                <span className="font-medium">USB Port:</span>{" "}
                <span className="font-mono">{iface.usb_port_path}</span>
              </div>
            )}
          </div>

          {/* Bus state & error counters (from diagnostics) */}
          {diag && (
            <div className="grid grid-cols-2 gap-x-4 gap-y-1">
              <div>
                <span className="font-medium">Bus State:</span> {diag.bus_state}
              </div>
              <div>
                <span className="font-medium">Errors:</span>{" "}
                TX={diag.tx_errors}, RX={diag.rx_errors}
              </div>
              {diag.encoder_firmware && (
                <div>
                  <span className="font-medium">Encoder FW:</span>{" "}
                  <span className="font-mono">{diag.encoder_firmware}</span>
                </div>
              )}
            </div>
          )}

          {/* Motor detail table */}
          {diag && diag.motors.length > 0 && (
            <div className="mt-1">
              <span className="font-medium text-[11px]">Motor Details:</span>
              <div className="mt-1 grid grid-cols-3 gap-1">
                {diag.motors.map((m) => (
                  <div
                    key={m.motor_id}
                    className={`flex items-center gap-1.5 rounded px-2 py-1 text-[11px] ${
                      m.responded
                        ? "bg-green-500/10 text-green-700"
                        : "bg-gray-500/10 text-gray-500"
                    }`}
                  >
                    <div
                      className={`w-1.5 h-1.5 rounded-full ${
                        m.responded ? "bg-green-500" : "bg-gray-400"
                      }`}
                    />
                    <span className="font-mono">#{m.motor_id}</span>
                    <span className="text-muted-foreground">{m.motor_type}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Role override */}
          <div className="flex items-center gap-2 mt-1">
            <span className="font-medium">Role Override:</span>
            <Select value={roleOverride || "auto"} onValueChange={(v) => onRoleOverride(v === "auto" ? "" : v)}>
              <SelectTrigger size="sm" className="w-[120px] text-[12px] bg-surface/50 backdrop-blur-[var(--glass-blur)] focus-visible:ring-highlight/25">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="bg-card backdrop-blur-[var(--glass-blur)] border-border">
                <SelectItem value="auto" className="text-[12px]">Auto-detect</SelectItem>
                <SelectItem value="leader" className="text-[12px]">Leader</SelectItem>
                <SelectItem value="follower" className="text-[12px]">Follower</SelectItem>
              </SelectContent>
            </Select>
            {roleOverride && (
              <span className="text-[10px] text-amber-500">overridden</span>
            )}
          </div>
        </div>
      )}

      {/* Inline error */}
      {error && (
        <div className="mt-2 flex items-center gap-1.5 text-[11px] text-destructive">
          <AlertCircle className="size-3 shrink-0" />
          {error}
        </div>
      )}
    </div>
  );
}
