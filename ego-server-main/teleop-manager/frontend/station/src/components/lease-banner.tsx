/**
 * Lease status and control banner shown between the header and main content.
 *
 * Handles all lease states:
 * 1. Acquiring -- animated pulse while Rust auto-acquires on connect
 * 2. Held -- compact success indicator with release button
 * 3. Denied -- warning with holder name and retry button
 * 4. No lease -- neutral prompt with acquire button
 * 5. Disconnected -- renders nothing
 *
 * Uses primitive selectors to prevent re-renders from unrelated state changes.
 */

import { useDoraStore } from "@/stores/doraStore";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ShieldCheck, ShieldAlert, Shield, Loader2 } from "lucide-react";

export function LeaseBanner() {
  const connectionStatus = useDoraStore((s) => s.connectionStatus);
  const leaseHeld = useDoraStore((s) => s.leaseHeld);
  const leaseAcquiring = useDoraStore((s) => s.leaseAcquiring);
  const leaseHolder = useDoraStore((s) => s.leaseHolder);

  // State 5: Disconnected -- nothing to show
  if (connectionStatus !== "connected") {
    return null;
  }

  // State 1: Acquiring lease (Rust IPC auto-acquire or manual request in progress)
  if (leaseAcquiring && !leaseHeld) {
    return (
      <Alert
        variant="info"
        icon={false}
        className="rounded-none border-x-0 border-t-0 py-2 transition-all duration-300"
      >
        <div className="flex items-center gap-2">
          <Loader2 className="size-3.5 text-info animate-spin" />
          <AlertDescription className="text-[12px] !mb-0 !opacity-100">
            Acquiring control lease...
          </AlertDescription>
        </div>
      </Alert>
    );
  }

  // State 2: Lease held -- compact success banner
  if (leaseHeld) {
    return (
      <Alert
        variant="success"
        icon={ShieldCheck}
        className="rounded-none border-x-0 border-t-0 py-2 transition-all duration-300"
      >
        <div className="flex items-center justify-between">
          <AlertTitle className="text-[13px] !mb-0">
            Control lease active
          </AlertTitle>
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-[11px] text-muted-foreground hover:text-foreground"
            onClick={() => useDoraStore.getState().releaseLease()}
          >
            Release
          </Button>
        </div>
      </Alert>
    );
  }

  // State 3: Denied -- another client holds the lease
  if (leaseHolder !== null) {
    return (
      <Alert
        variant="warning"
        icon={ShieldAlert}
        className="rounded-none border-x-0 border-t-0 transition-all duration-300"
      >
        <div className="flex items-center justify-between">
          <div>
            <AlertTitle className="text-[13px]">Read-only mode</AlertTitle>
            <AlertDescription>
              Control lease held by{" "}
              <span className="font-medium">{leaseHolder}</span>
            </AlertDescription>
          </div>
          <Button
            variant="outline"
            size="sm"
            className="h-7 text-[11px] shrink-0"
            onClick={() => useDoraStore.getState().acquireLease("station")}
          >
            Request Lease
          </Button>
        </div>
      </Alert>
    );
  }

  // State 4: No lease, not acquiring, no holder -- edge case (released or never acquired)
  return (
    <Alert
      variant="info"
      icon={Shield}
      className="rounded-none border-x-0 border-t-0 transition-all duration-300"
    >
      <div className="flex items-center justify-between">
        <div>
          <AlertTitle className="text-[13px]">No control lease</AlertTitle>
          <AlertDescription>
            Acquire a lease to enable teleop and recording controls
          </AlertDescription>
        </div>
        <Button
          variant="outline"
          size="sm"
          className="h-7 text-[11px] shrink-0"
          onClick={() => useDoraStore.getState().acquireLease("station")}
        >
          Acquire Lease
        </Button>
      </div>
    </Alert>
  );
}
