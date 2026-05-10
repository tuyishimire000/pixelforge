/**
 * Compact, always-visible navbar indicator showing connection status
 * to all backend services: Dora, API, and S3/MinIO.
 *
 * Default view: three labeled dots with the worst-of border tint.
 * Click: opens a popover with per-service detail rows.
 */

import { useEffect, useState } from "react";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { Popover } from "radix-ui";
import { useDoraStore } from "@/stores/doraStore";
import { useSessionStore } from "@/stores/sessionStore";
import { useUploadStore } from "@/stores/uploadStore";
import type { ApiConnectivity } from "@/lib/tauri";
import { commands, EVENTS } from "@/lib/tauri";
import { cn } from "@/lib/utils";

const DEFAULT_SOCKET_PATH = "/tmp/dora_teleop_control.sock";

// ---------------------------------------------------------------------------
// Health types & styling
// ---------------------------------------------------------------------------

type ServiceHealth = "ok" | "degraded" | "down" | "inactive" | "unknown";

const DOT_CLASS: Record<ServiceHealth, string> = {
  ok: "bg-emerald-500",
  degraded: "bg-amber-500 animate-pulse",
  down: "bg-destructive",
  inactive: "bg-muted-foreground/40",
  unknown: "bg-muted-foreground/40",
};

const STATUS_LABEL: Record<ServiceHealth, string> = {
  ok: "Connected",
  degraded: "Degraded",
  down: "Disconnected",
  inactive: "No Session",
  unknown: "Checking...",
};

const STATUS_TEXT_CLASS: Record<ServiceHealth, string> = {
  ok: "text-emerald-600 dark:text-emerald-400",
  degraded: "text-amber-600 dark:text-amber-400",
  down: "text-destructive",
  inactive: "text-muted-foreground",
  unknown: "text-muted-foreground",
};

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function ServiceStatusIndicator() {
  // --- Dora ---
  const doraStatus = useDoraStore((s) => s.connectionStatus);
  const reconnectAttempt = useDoraStore((s) => s.reconnectAttempt);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);

  // Session-aware health: when no session is running, being disconnected
  // from the Dora socket is expected — show neutral "inactive" instead of red.
  const sessionActive = sessionStatus === "starting" || sessionStatus === "running";
  const doraHealth: ServiceHealth =
    doraStatus === "connected"
      ? "ok"
      : doraStatus === "connecting" || doraStatus === "reconnecting"
        ? "degraded"
        : sessionActive
          ? "down"        // session running but socket lost — real problem
          : "inactive";   // no session — disconnected is expected

  let doraDetail: string | undefined;
  if (doraStatus === "reconnecting" && reconnectAttempt > 0) {
    doraDetail = `Reconnecting (attempt ${reconnectAttempt})`;
  } else if (doraStatus === "connecting") {
    doraDetail = "Connecting...";
  }

  // --- API ---
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [apiFailures, setApiFailures] = useState(0);

  useEffect(() => {
    commands.getConnectivity().then((c) => {
      setApiOnline(c.online);
      setApiFailures(c.consecutive_failures);
    }).catch(() => {});

    let unlisten: UnlistenFn | null = null;
    let cancelled = false;
    listen<ApiConnectivity>(EVENTS.CONNECTIVITY_CHANGED, (event) => {
      setApiOnline(event.payload.online);
      setApiFailures(event.payload.consecutive_failures);
    }).then((fn) => {
      if (cancelled) fn();
      else unlisten = fn;
    });

    return () => {
      cancelled = true;
      unlisten?.();
    };
  }, []);

  const apiHealth: ServiceHealth =
    apiOnline === null ? "unknown" : apiOnline ? "ok" : "down";

  let apiDetail: string | undefined;
  if (!apiOnline && apiFailures > 0) {
    apiDetail = `${apiFailures} consecutive failure${apiFailures !== 1 ? "s" : ""}`;
  }

  // --- S3/MinIO (inferred from upload failures) ---
  const failedCount = useUploadStore(
    (s) => s.queue.filter((i) => i.status === "failed").length,
  );
  const s3Health: ServiceHealth = failedCount > 0 ? "degraded" : "ok";
  const s3Detail = failedCount > 0
    ? `${failedCount} failed upload${failedCount !== 1 ? "s" : ""}`
    : undefined;

  // --- Aggregate: worst-of for the trigger border color ---
  const allHealths = [doraHealth, apiHealth, s3Health];
  const worstHealth: ServiceHealth = allHealths.includes("down")
    ? "down"
    : allHealths.includes("degraded")
      ? "degraded"
      : allHealths.includes("unknown")
        ? "unknown"
        : "ok";

  const services: {
    label: string;
    health: ServiceHealth;
    detail?: string;
    onReconnect?: () => void;
  }[] = [
    { label: "Dora", health: doraHealth, detail: doraDetail, onReconnect: doraHealth === "down" ? () => commands.connect(DEFAULT_SOCKET_PATH) : undefined },
    { label: "API", health: apiHealth, detail: apiDetail },
    { label: "S3 / MinIO", health: s3Health, detail: s3Detail },
  ];

  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button
          type="button"
          className={cn(
            "flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-[11px] font-medium transition-colors cursor-pointer",
            worstHealth === "ok"
              ? "border-border bg-muted/50 text-muted-foreground hover:bg-muted"
              : worstHealth === "degraded"
                ? "border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400 hover:bg-amber-500/20"
                : "border-destructive/40 bg-destructive/10 text-destructive hover:bg-destructive/20",
          )}
        >
          <Dot health={doraHealth} />
          <Dot health={apiHealth} />
          <Dot health={s3Health} />
          <span className="ml-0.5">Services</span>
        </button>
      </Popover.Trigger>

      <Popover.Portal>
        <Popover.Content
          side="bottom"
          align="end"
          sideOffset={8}
          className="z-50 w-64 rounded-lg border border-border bg-card p-3 shadow-lg animate-in fade-in-0 zoom-in-95"
        >
          <p className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wider mb-2">
            Service Status
          </p>
          <div className="space-y-2.5">
            {services.map((svc) => (
              <ServiceRow key={svc.label} {...svc} />
            ))}
          </div>
          <Popover.Arrow className="fill-border" />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function Dot({ health }: { health: ServiceHealth }) {
  return (
    <span className={cn("inline-block h-2 w-2 rounded-full shrink-0", DOT_CLASS[health])} />
  );
}

function ServiceRow({
  label,
  health,
  detail,
  onReconnect,
}: {
  label: string;
  health: ServiceHealth;
  detail?: string;
  onReconnect?: () => void;
}) {
  return (
    <div className="flex items-center gap-2.5">
      <Dot health={health} />
      <div className="flex-1 min-w-0">
        <div className="flex items-center justify-between">
          <span className="text-[12px] font-medium">{label}</span>
          <span className={cn("text-[11px] font-medium", STATUS_TEXT_CLASS[health])}>
            {STATUS_LABEL[health]}
          </span>
        </div>
        {detail && (
          <p className="text-[10px] text-muted-foreground truncate">{detail}</p>
        )}
        {onReconnect && (
          <button
            type="button"
            onClick={onReconnect}
            className="mt-1 text-[10px] font-medium text-primary hover:underline cursor-pointer"
          >
            Reconnect
          </button>
        )}
      </div>
    </div>
  );
}
