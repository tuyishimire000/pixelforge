/**
 * Teleop enable/disable toggle with dynamic per-arm status display.
 *
 * Renders per-arm Leader/Follower/TrackingError when arms array is populated.
 * Falls back to flat aggregate fields when arms is empty (backward compat).
 * Shows "Bimanual" badge when bimanual mode is active.
 *
 * Lease-aware: toggle disabled when lease not held or not connected.
 *
 * Keyboard shortcut hint: Ctrl+E
 */

import { useDoraStore } from "@/stores/doraStore";
import type { ArmInfo } from "@/lib/tauri";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

// ---------------------------------------------------------------------------
// Arm name formatting
// ---------------------------------------------------------------------------

function prettyArmLabel(name: string): string {
  return name
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

// ---------------------------------------------------------------------------
// Per-arm status section
// ---------------------------------------------------------------------------

function ArmStatusSection({
  arm,
  showLabel,
}: {
  arm: ArmInfo;
  showLabel: boolean;
}) {
  return (
    <div className="flex flex-col gap-1.5 text-[12px]">
      {showLabel && (
        <div className="text-[11px] font-semibold text-foreground/80 uppercase tracking-wide">
          {prettyArmLabel(arm.name)}
        </div>
      )}
      <div className="flex items-center justify-between">
        <span className="text-muted-foreground">Leader</span>
        <StatusDot connected={arm.leader_connected} />
      </div>
      <div className="flex items-center justify-between">
        <span className="text-muted-foreground">Follower</span>
        <StatusDot connected={arm.follower_connected} />
      </div>
      <div className="flex items-center justify-between">
        <span className="text-muted-foreground">Tracking Error</span>
        <span
          className={
            arm.tracking_error > 0.1
              ? "font-mono text-warning"
              : "font-mono text-muted-foreground"
          }
        >
          {arm.tracking_error.toFixed(3)}
        </span>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function TeleopToggle() {
  const teleopEnabled = useDoraStore((s) => s.teleopEnabled);
  const leaderConnected = useDoraStore((s) => s.leaderConnected);
  const followerConnected = useDoraStore((s) => s.followerConnected);
  const trackingError = useDoraStore((s) => s.trackingError);
  const leaseHeld = useDoraStore((s) => s.leaseHeld);
  const connectionStatus = useDoraStore((s) => s.connectionStatus);
  const toggleTeleop = useDoraStore((s) => s.toggleTeleop);
  const arms = useDoraStore((s) => s.arms);
  const bimanual = useDoraStore((s) => s.bimanual);
  const controlMode = useDoraStore((s) => s.controlMode);
  const modelLoaded = useDoraStore((s) => s.modelLoaded);
  const toggleControlMode = useDoraStore((s) => s.toggleControlMode);

  const canToggle = leaseHeld && connectionStatus === "connected";

  return (
    <Card className="py-4">
      <CardHeader className="pb-0">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CardTitle className="text-[14px] font-sans font-semibold">Teleoperation</CardTitle>
            {bimanual && (
              <Badge variant="inline" className="text-[10px]">
                Bimanual
              </Badge>
            )}
          </div>
          <Badge
            variant="inline"
            className={teleopEnabled ? "bg-success text-success-foreground" : ""}
          >
            {teleopEnabled ? "ON" : "OFF"}
          </Badge>
        </div>
        <CardDescription className="text-[12px]">
          {canToggle ? "Ctrl+E to toggle" : ""}
        </CardDescription>
      </CardHeader>

      <CardContent className="flex flex-col gap-3">
        {/* Toggle button */}
        <Button
          variant={teleopEnabled ? "destructive" : "highlight"}
          size="sm"
          className="w-full"
          disabled={!canToggle}
          onClick={() => toggleTeleop()}
        >
          {teleopEnabled ? "Disable Teleop" : "Enable Teleop"}
        </Button>

        {/* Control mode toggle -- outline (grey) per Station UI Rules */}
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="w-full">
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                disabled={!modelLoaded || !canToggle}
                onClick={() => toggleControlMode()}
              >
                {controlMode === "teleop" ? "Switch to Policy" : "Switch to Teleop"}
              </Button>
            </span>
          </TooltipTrigger>
          {!modelLoaded && (
            <TooltipContent side="left">No model loaded</TooltipContent>
          )}
        </Tooltip>

        {/* Status hint when disabled */}
        {!canToggle && (
          <p className="text-[12px] text-muted-foreground text-center">
            {connectionStatus !== "connected"
              ? "Connect to Dora to enable teleop"
              : "Acquire control lease to enable teleop"}
          </p>
        )}

        {/* Dynamic arm status (per-arm when available, flat fallback otherwise) */}
        {arms.length > 0 ? (
          <div className="flex flex-col gap-3">
            {arms.map((arm) => (
              <ArmStatusSection
                key={arm.name}
                arm={arm}
                showLabel={arms.length > 1}
              />
            ))}
          </div>
        ) : (
          /* Backward compat: flat aggregate fields when arms array is empty */
          <div className="flex flex-col gap-1.5 text-[12px]">
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Leader</span>
              <StatusDot connected={leaderConnected} />
            </div>
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Follower</span>
              <StatusDot connected={followerConnected} />
            </div>
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Tracking Error</span>
              <span
                className={
                  trackingError > 0.1
                    ? "font-mono text-warning"
                    : "font-mono text-muted-foreground"
                }
              >
                {trackingError.toFixed(3)}
              </span>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Status dot
// ---------------------------------------------------------------------------

function StatusDot({ connected }: { connected: boolean }) {
  return (
    <span className="flex items-center gap-1.5">
      <span
        className={`inline-block h-2 w-2 rounded-full ${
          connected ? "bg-success" : "bg-destructive"
        }`}
      />
      <span className="font-mono">
        {connected ? "OK" : "--"}
      </span>
    </span>
  );
}
