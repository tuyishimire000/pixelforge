/**
 * Compact session info bar for the recording page header.
 *
 * Shows session status with uptime, live hardware health indicators,
 * a View YAML button, and a Stop Session button.
 */

import { useState, useEffect } from "react";
import { useSessionStore } from "@/stores/sessionStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import { useDoraStore } from "@/stores/doraStore";
import { YamlViewerDialog } from "@/components/yaml-viewer-dialog";
import { Button } from "@/components/ui/button";
import {
  Square,
  Loader2,
  FileCode2,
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

export function SessionBar() {
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const sessionStartedAt = useSessionStore((s) => s.sessionStartedAt);
  const stopSession = useSessionStore((s) => s.stopSession);
  const dataflowHealth = useSessionStore((s) => s.dataflowHealth);
  const armHealth = useSessionStore((s) => s.armHealth);
  const canHealth = useSessionStore((s) => s.canHealth);

  const profile = useHardwareStore((s) => s.profile);

  const [yamlOpen, setYamlOpen] = useState(false);

  const uptime = useUptime(sessionStartedAt);

  const isRunning = sessionStatus === "running";
  const isStopping = sessionStatus === "stopping";

  if (!isRunning && !isStopping) return null;

  // CAN stats — canHealth state values are Linux CAN controller states:
  // "ERROR-ACTIVE" = healthy, "ERROR-PASSIVE"/"BUS-OFF"/"STOPPED" = degraded
  const canInterfaces = canHealth?.interfaces ?? [];
  const canUp = canInterfaces.filter((i) => i.state === "ERROR-ACTIVE").length;
  const canTotal = canInterfaces.length || (profile?.can_interfaces?.length ?? 0);
  const canErrors = canInterfaces.reduce((sum, i) => sum + i.tx_errors + i.rx_errors, 0);

  // Arm stats
  const armsOk = armHealth?.all_connected ?? true;

  // Cameras — show actual count from dataflow, warn when cameras are missing
  const availableCameras = useDoraStore((s) => s.availableCameras);
  const expectedCameras = useDoraStore((s) => s.expectedCameras);
  const camerasActive = availableCameras.length;
  const camerasExpected = expectedCameras.length;
  const camerasMissing = camerasExpected > 0 && camerasActive < camerasExpected;

  // Dataflow
  const nodeCount = dataflowHealth?.node_count ?? dataflowHealth?.nodes?.length ?? 0;

  return (
    <>
      <div className="flex items-center gap-3 text-[12px]">
        {/* Running indicator + uptime */}
        <div className="flex items-center gap-1.5">
          <span className="relative flex size-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
            <span className="relative inline-flex size-2 rounded-full bg-emerald-500" />
          </span>
          <span className="font-mono text-muted-foreground tabular-nums">{uptime}</span>
        </div>

        <span className="text-border">|</span>

        {/* CAN */}
        {canTotal > 0 && (
          <span className={`text-muted-foreground ${canErrors > 0 ? "text-amber-500" : ""}`}>
            CAN {canUp}/{canTotal}
            {canErrors > 0 && (
              <span className="ml-1 text-amber-500">({canErrors} err)</span>
            )}
          </span>
        )}

        {/* Arms */}
        {armHealth && (
          <span className={armsOk ? "text-muted-foreground" : "text-amber-500"}>
            {armsOk ? (
              <>Arms OK</>
            ) : (
              <span className="inline-flex items-center gap-0.5">
                <AlertTriangle className="size-3" />
                Arms
              </span>
            )}
          </span>
        )}

        {/* Nodes */}
        {nodeCount > 0 && (
          <span className="text-muted-foreground">
            {nodeCount} nodes
          </span>
        )}

        {/* Cameras */}
        {camerasExpected > 0 && (
          <span className={camerasMissing ? "text-amber-500" : "text-muted-foreground"}>
            {camerasMissing ? (
              <span className="inline-flex items-center gap-0.5">
                <AlertTriangle className="size-3" />
                {camerasActive}/{camerasExpected} cams
              </span>
            ) : (
              <>{camerasActive} cam{camerasActive !== 1 ? "s" : ""}</>
            )}
          </span>
        )}

        <span className="text-border">|</span>

        {/* YAML button */}
        <Button
          variant="ghost"
          size="sm"
          className="h-6 px-2 text-[11px] gap-1"
          onClick={() => setYamlOpen(true)}
        >
          <FileCode2 className="size-3" />
          YAML
        </Button>

        {/* Stop button */}
        <Button
          variant="ghost"
          size="sm"
          className="h-6 px-2 text-[11px] gap-1 text-destructive hover:text-destructive"
          onClick={stopSession}
          disabled={isStopping}
        >
          {isStopping ? (
            <Loader2 className="size-3 animate-spin" />
          ) : (
            <Square className="size-3" />
          )}
          {isStopping ? "Stopping" : "Stop"}
        </Button>
      </div>

      <YamlViewerDialog open={yamlOpen} onOpenChange={setYamlOpen} />
    </>
  );
}
