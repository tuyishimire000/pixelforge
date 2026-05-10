/**
 * Session status badge -- compact status indicator for the app header.
 *
 * Shows session state with color-coded dot and status text:
 *   - idle:     gray dot, "No Session"
 *   - starting: pulsing yellow dot, "Starting..."
 *   - running:  green dot, "Session Running" (expandable: health details)
 *   - stopping: yellow dot, "Stopping..."
 *   - crashed:  pulsing red dot, "Session Crashed" (expandable: crash recovery)
 *
 * Expandable dropdown shows DataflowHealth stats (running) or CrashRecovery (crashed).
 */

import { useRef, useEffect } from "react";
import { useSessionStore } from "@/stores/sessionStore";
import { CrashRecovery } from "@/components/crash-recovery";
import {
  Activity,
  ChevronDown,
  ChevronUp,
  Cpu,
  MemoryStick,
} from "lucide-react";

// ---------------------------------------------------------------------------
// Status config
// ---------------------------------------------------------------------------

const STATUS_CONFIG = {
  idle: {
    dotClass: "bg-muted-foreground",
    pulse: false,
    label: "No Session",
    textClass: "text-muted-foreground",
    expandable: false,
  },
  starting: {
    dotClass: "bg-yellow-500",
    pulse: true,
    label: "Starting...",
    textClass: "text-yellow-600 dark:text-yellow-400",
    expandable: false,
  },
  running: {
    dotClass: "bg-emerald-500",
    pulse: false,
    label: "Session Running",
    textClass: "text-emerald-600 dark:text-emerald-400",
    expandable: true,
  },
  stopping: {
    dotClass: "bg-yellow-500",
    pulse: false,
    label: "Stopping...",
    textClass: "text-yellow-600 dark:text-yellow-400",
    expandable: false,
  },
  crashed: {
    dotClass: "bg-red-500",
    pulse: true,
    label: "Session Crashed",
    textClass: "text-red-600 dark:text-red-400",
    expandable: true,
  },
  stopped: {
    dotClass: "bg-muted-foreground",
    pulse: false,
    label: "Stopped",
    textClass: "text-muted-foreground",
    expandable: false,
  },
} as const;

// ---------------------------------------------------------------------------
// Health details panel (when running and expanded)
// ---------------------------------------------------------------------------

function HealthDetails() {
  const health = useSessionStore((s) => s.dataflowHealth);

  if (!health) {
    return (
      <div className="px-3 py-2 text-[11px] text-muted-foreground">
        Waiting for health data...
      </div>
    );
  }

  return (
    <div className="px-3 py-2 space-y-2">
      <div className="flex items-center gap-2 text-xs">
        <Activity className="size-3 text-emerald-500" />
        <span className="font-medium truncate">{health.name}</span>
        {health.node_count != null && (
          <span className="text-muted-foreground ml-auto">
            {health.node_count} node{health.node_count !== 1 ? "s" : ""}
          </span>
        )}
      </div>
      {(health.cpu != null || health.memory != null) && (
        <div className="flex items-center gap-4 text-[11px]">
          {health.cpu != null && (
            <div className="flex items-center gap-1 text-muted-foreground">
              <Cpu className="size-3" />
              <span className="font-mono">{health.cpu.toFixed(1)}%</span>
            </div>
          )}
          {health.memory != null && (
            <div className="flex items-center gap-1 text-muted-foreground">
              <MemoryStick className="size-3" />
              <span className="font-mono">{health.memory.toFixed(1)}%</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// SessionBadge
// ---------------------------------------------------------------------------

export function SessionBadge() {
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const badgeExpanded = useSessionStore((s) => s.badgeExpanded);
  const toggleBadge = useSessionStore((s) => s.toggleBadge);
  const dropdownRef = useRef<HTMLDivElement>(null);

  const config = STATUS_CONFIG[sessionStatus] ?? STATUS_CONFIG.idle;

  // Close dropdown when clicking outside
  useEffect(() => {
    if (!badgeExpanded) return;

    function handleClick(e: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        toggleBadge();
      }
    }

    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [badgeExpanded, toggleBadge]);

  return (
    <div className="relative" ref={dropdownRef}>
      {/* Badge pill */}
      <button
        type="button"
        onClick={config.expandable ? toggleBadge : undefined}
        className={`
          inline-flex items-center gap-1.5 rounded-full px-3 py-1
          bg-surface border border-border text-[11px] font-medium
          transition-colors
          ${config.expandable ? "cursor-pointer hover:bg-hover" : "cursor-default"}
          ${config.textClass}
        `}
      >
        {/* Status dot */}
        <span className="relative flex size-2">
          {config.pulse && (
            <span
              className={`absolute inline-flex size-full rounded-full opacity-75 animate-ping ${config.dotClass}`}
            />
          )}
          <span className={`relative inline-flex size-2 rounded-full ${config.dotClass}`} />
        </span>

        {/* Status label */}
        <span>{config.label}</span>

        {/* Expand chevron (only when expandable) */}
        {config.expandable &&
          (badgeExpanded ? (
            <ChevronUp className="size-3" />
          ) : (
            <ChevronDown className="size-3" />
          ))}
      </button>

      {/* Dropdown panel */}
      {badgeExpanded && config.expandable && (
        <div
          className="
            absolute right-0 top-full mt-2 z-50
            min-w-[280px] max-w-[360px]
            rounded-lg border border-border bg-card
            backdrop-blur-[var(--glass-blur)]
            shadow-lg
          "
        >
          {sessionStatus === "running" && <HealthDetails />}
          {sessionStatus === "crashed" && <CrashRecovery />}
        </div>
      )}
    </div>
  );
}
