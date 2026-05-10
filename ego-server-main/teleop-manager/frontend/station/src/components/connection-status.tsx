/**
 * Connection status indicator showing a colored dot + label.
 *
 * Subscribes to doraStore with primitive selectors to prevent
 * unnecessary re-renders from unrelated state changes.
 */

import { useDoraStore } from "@/stores/doraStore";
import { Badge } from "@/components/ui/badge";
import { commands } from "@/lib/tauri";

const DEFAULT_SOCKET_PATH = "/tmp/dora_teleop_control.sock";

export function ConnectionStatus() {
  const connectionStatus = useDoraStore((state) => state.connectionStatus);
  const reconnectAttempt = useDoraStore((state) => state.reconnectAttempt);

  const config = STATUS_CONFIG[connectionStatus];
  const isDisconnected = connectionStatus === "disconnected";

  return (
    <Badge
      variant="chip"
      className={`gap-1.5 font-mono ${isDisconnected ? "cursor-pointer hover:bg-muted" : ""}`}
      onClick={isDisconnected ? () => commands.connect(DEFAULT_SOCKET_PATH) : undefined}
      title={isDisconnected ? "Click to reconnect" : undefined}
    >
      <span
        className={`inline-block h-2 w-2 rounded-full ${config.dotClass}`}
      />
      {config.label}
      {connectionStatus === "reconnecting" && reconnectAttempt > 0 && (
        <span className="text-muted-foreground">({reconnectAttempt})</span>
      )}
    </Badge>
  );
}

// ---------------------------------------------------------------------------
// Status configuration
// ---------------------------------------------------------------------------

const STATUS_CONFIG: Record<
  string,
  { label: string; dotClass: string }
> = {
  connected: {
    label: "Connected",
    dotClass: "bg-success",
  },
  connecting: {
    label: "Connecting...",
    dotClass: "bg-warning animate-pulse",
  },
  reconnecting: {
    label: "Reconnecting...",
    dotClass: "bg-warning animate-pulse",
  },
  disconnected: {
    label: "Disconnected",
    dotClass: "bg-destructive",
  },
};
