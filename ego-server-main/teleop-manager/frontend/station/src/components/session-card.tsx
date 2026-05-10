/**
 * Session card for the tasks page detail panel.
 *
 * Renders when a Dora session is running. Shows session health,
 * hardware summary, and action buttons (Stop, View YAML, Go to Recording).
 */

import { useState, useEffect } from "react";
import { useSessionStore } from "@/stores/sessionStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import { YamlViewerDialog } from "@/components/yaml-viewer-dialog";
import { Button } from "@/components/ui/button";
import {
  Square,
  Loader2,
  FileCode2,
  ArrowRight,
  AlertTriangle,
} from "lucide-react";

// ---------------------------------------------------------------------------
// Uptime hook
// ---------------------------------------------------------------------------

function useUptime(startedAt: number | null): string {
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    if (!startedAt) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [startedAt]);

  if (!startedAt) return "0:00";

  const elapsed = Math.max(0, Math.floor((now - startedAt) / 1000));
  const m = Math.floor(elapsed / 60);
  const s = elapsed % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function SessionCard() {
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const sessionStartedAt = useSessionStore((s) => s.sessionStartedAt);
  const stopSession = useSessionStore((s) => s.stopSession);
  const navigate = useSessionStore((s) => s.navigate);
  const dataflowHealth = useSessionStore((s) => s.dataflowHealth);
  const armHealth = useSessionStore((s) => s.armHealth);
  const canHealth = useSessionStore((s) => s.canHealth);

  const profile = useHardwareStore((s) => s.profile);

  const [yamlOpen, setYamlOpen] = useState(false);

  const uptime = useUptime(sessionStartedAt);

  const isRunning = sessionStatus === "running";
  const isStopping = sessionStatus === "stopping";

  if (!isRunning && !isStopping) return null;

  // Hardware summary
  const robotType = profile?.inferred_robot_type ?? null;
  const armPlatform = profile?.arm_platform ?? null;
  const camerasAssigned = Object.keys(profile?.camera_assignments ?? {}).length;

  // CAN stats — canHealth state values are Linux CAN controller states:
  // "ERROR-ACTIVE" = healthy, "ERROR-PASSIVE"/"BUS-OFF"/"STOPPED" = degraded
  const canInterfaces = canHealth?.interfaces ?? [];
  const canUp = canInterfaces.filter((i) => i.state === "ERROR-ACTIVE").length;
  const canTotal = canInterfaces.length || (profile?.can_interfaces?.length ?? 0);
  const canTxErrors = canInterfaces.reduce((sum, i) => sum + i.tx_errors, 0);
  const canRxErrors = canInterfaces.reduce((sum, i) => sum + i.rx_errors, 0);

  // Dataflow
  const nodeCount = dataflowHealth?.node_count ?? dataflowHealth?.nodes?.length ?? 0;

  return (
    <>
      <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-emerald-500/30 p-4 space-y-4">
        {/* Header: status + uptime */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="relative flex size-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
              <span className="relative inline-flex size-2 rounded-full bg-emerald-500" />
            </span>
            <span className="text-sm font-medium text-emerald-600 dark:text-emerald-400">
              Session Running
            </span>
          </div>
          <span className="text-sm font-mono text-muted-foreground tabular-nums">{uptime}</span>
        </div>

        {/* Hardware summary */}
        <div className="space-y-2">
          <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
            Hardware
          </p>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[12px]">
            {(robotType || armPlatform) && (
              <div className="text-muted-foreground col-span-2">
                Robot: {robotType ?? "unknown"}
                {armPlatform && <> · {armPlatform}</>}
              </div>
            )}
            {canTotal > 0 && (
              <div className="text-muted-foreground">
                CAN: {canUp}/{canTotal} up
              </div>
            )}
            <div className="text-muted-foreground">
              Cameras: {camerasAssigned} assigned
            </div>
            {nodeCount > 0 && (
              <div className="text-muted-foreground">
                Nodes: {nodeCount}
              </div>
            )}
          </div>
        </div>

        {/* Live health */}
        {(armHealth || (canTxErrors + canRxErrors > 0)) && (
          <div className="space-y-2">
            <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
              Live Health
            </p>
            <div className="space-y-1 text-[12px]">
              {armHealth?.arms.map((arm) => (
                <div key={arm.name} className="flex items-center gap-2">
                  <span className="text-muted-foreground capitalize w-20 truncate">{arm.name}:</span>
                  <span className="inline-flex items-center gap-1">
                    Leader{" "}
                    <span className={`inline-block size-1.5 rounded-full ${arm.leader_connected ? "bg-emerald-500" : "bg-destructive"}`} />
                  </span>
                  <span className="inline-flex items-center gap-1">
                    Follower{" "}
                    <span className={`inline-block size-1.5 rounded-full ${arm.follower_connected ? "bg-emerald-500" : "bg-destructive"}`} />
                  </span>
                </div>
              ))}
              {(canTxErrors + canRxErrors > 0) && (
                <div className="flex items-center gap-1.5 text-amber-500">
                  <AlertTriangle className="size-3" />
                  CAN errors: {canTxErrors} TX / {canRxErrors} RX
                </div>
              )}
              {armHealth && !armHealth.all_connected && (
                <div className="flex items-center gap-1.5 text-amber-500">
                  <AlertTriangle className="size-3" />
                  Some arms disconnected
                </div>
              )}
            </div>
          </div>
        )}

        {/* Action buttons */}
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5 text-[12px]"
            onClick={() => setYamlOpen(true)}
          >
            <FileCode2 className="size-3.5" />
            View YAML
          </Button>
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5 text-[12px]"
            onClick={() => navigate("record")}
          >
            Go to Recording
            <ArrowRight className="size-3.5" />
          </Button>
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5 text-[12px] text-destructive hover:text-destructive"
            onClick={stopSession}
            disabled={isStopping}
          >
            {isStopping ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Square className="size-3.5" />
            )}
            {isStopping ? "Stopping..." : "Stop Session"}
          </Button>
        </div>
      </div>

      <YamlViewerDialog open={yamlOpen} onOpenChange={setYamlOpen} />
    </>
  );
}
