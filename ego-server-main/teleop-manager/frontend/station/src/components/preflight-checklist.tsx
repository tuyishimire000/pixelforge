/**
 * Pre-flight checklist component with live pass/fail/warning status per item.
 *
 * Auto-runs checks on mount and re-runs every 5 seconds for system resource
 * monitoring (disk, RAM). Renders fix hints and actionable buttons for failures
 * (e.g. "Bring up" CAN interface, "Configure" link to hardware setup).
 *
 * Uses sessionStore for preflight state and hardwareStore for hardware profile
 * change detection (hotplug re-triggers checks).
 */

import { useEffect, useRef, useCallback } from "react";
import { invoke } from "@tauri-apps/api/core";
import { useSessionStore } from "@/stores/sessionStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import { useTaskStore } from "@/stores/taskStore";
import type { PreflightCheck, PreflightStatus } from "@/lib/types";
import {
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Loader2,
  RefreshCw,
} from "lucide-react";

// ---------------------------------------------------------------------------
// Status helpers
// ---------------------------------------------------------------------------

function isChecking(status: PreflightStatus): boolean {
  return status.type === "checking";
}

function isPassed(status: PreflightStatus): boolean {
  return status.type === "passed";
}

function isWarning(status: PreflightStatus): boolean {
  return status.type === "warning";
}

function isFailed(status: PreflightStatus): boolean {
  return status.type === "failed";
}

function getStatusMessage(status: PreflightStatus): string | null {
  if ("message" in status) return status.message;
  return null;
}

// ---------------------------------------------------------------------------
// Status icon
// ---------------------------------------------------------------------------

function StatusIcon({ status }: { status: PreflightStatus }) {
  if (isChecking(status)) {
    return <Loader2 className="size-4 text-muted-foreground animate-spin" />;
  }
  if (isPassed(status)) {
    return <CheckCircle2 className="size-4 text-emerald-500" />;
  }
  if (isWarning(status)) {
    return <AlertTriangle className="size-4 text-yellow-500" />;
  }
  if (isFailed(status)) {
    return <XCircle className="size-4 text-destructive" />;
  }
  return <Loader2 className="size-4 text-muted-foreground animate-spin" />;
}

// ---------------------------------------------------------------------------
// Fix action button
// ---------------------------------------------------------------------------

function FixActionButton({
  fixAction,
  navigate,
}: {
  fixAction: string;
  navigate: (page: "dashboard" | "tasks" | "record" | "history" | "settings") => void;
}) {
  if (fixAction.startsWith("enable_can:")) {
    const canName = fixAction.slice("enable_can:".length);
    return (
      <button
        type="button"
        onClick={() => {
          invoke("enable_can_interface", {
            interfaceName: canName,
            bitrate: 1000000,
          }).catch(console.error);
        }}
        className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
      >
        Bring up
      </button>
    );
  }

  if (fixAction === "navigate:hardware_setup") {
    return (
      <button
        type="button"
        onClick={() => navigate("settings")}
        className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
      >
        Configure
      </button>
    );
  }

  if (fixAction === "navigate:task_list") {
    return (
      <span className="text-[11px] text-muted-foreground italic">
        Select a task above
      </span>
    );
  }

  return null;
}

// ---------------------------------------------------------------------------
// Check item row
// ---------------------------------------------------------------------------

function CheckItem({
  check,
  navigate,
}: {
  check: PreflightCheck;
  navigate: (page: "dashboard" | "tasks" | "record" | "history" | "settings") => void;
}) {
  const failed = isFailed(check.status);
  const passed = isPassed(check.status);
  const warning = isWarning(check.status);
  const message = getStatusMessage(check.status);

  // Critical checks get a left border (red when failed, green when passed)
  const borderColor = check.is_critical
    ? failed
      ? "border-l-2 border-l-destructive"
      : passed
        ? "border-l-2 border-l-emerald-500"
        : "border-l-2 border-l-transparent"
    : "";

  return (
    <div
      className={`flex items-start gap-3 px-3 py-2 rounded-md ${borderColor} ${
        warning && !check.is_critical ? "opacity-80" : ""
      }`}
    >
      <div className="mt-0.5 shrink-0">
        <StatusIcon status={check.status} />
      </div>

      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span
            className={`text-sm ${
              check.is_critical ? "font-medium" : "text-muted-foreground"
            }`}
          >
            {check.label}
          </span>
        </div>

        {/* Fix hint text for failed or warning checks */}
        {(failed || warning) && check.fix_hint && (
          <p className="text-[11px] text-muted-foreground mt-0.5">
            {check.fix_hint}
          </p>
        )}

        {/* Status message (error/warning detail) */}
        {message && !check.fix_hint && (
          <p className="text-[11px] text-muted-foreground mt-0.5">{message}</p>
        )}
      </div>

      {/* Fix action button */}
      {(failed || warning) && check.fix_action && (
        <div className="shrink-0 mt-0.5">
          <FixActionButton fixAction={check.fix_action} navigate={navigate} />
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Summary line
// ---------------------------------------------------------------------------

function CheckSummary({ checks }: { checks: PreflightCheck[] }) {
  const criticalFailed = checks.filter(
    (c) => c.is_critical && isFailed(c.status),
  ).length;
  const warnings = checks.filter((c) => isWarning(c.status)).length;

  if (criticalFailed > 0) {
    return (
      <span className="text-sm font-medium text-destructive">
        {criticalFailed} critical issue{criticalFailed !== 1 ? "s" : ""}
        {warnings > 0 && (
          <span className="text-muted-foreground font-normal">
            {" "}
            and {warnings} warning{warnings !== 1 ? "s" : ""}
          </span>
        )}
      </span>
    );
  }

  if (warnings > 0) {
    return (
      <span className="text-sm text-muted-foreground">
        All critical checks passed
        <span className="text-yellow-500 ml-1">
          ({warnings} warning{warnings !== 1 ? "s" : ""})
        </span>
      </span>
    );
  }

  return (
    <span className="text-sm font-medium text-emerald-500">
      All checks passed
    </span>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

const REFRESH_INTERVAL_MS = 5_000;

export function PreflightChecklist() {
  const checks = useSessionStore((s) => s.preflightChecks);
  const runPreflightChecks = useSessionStore((s) => s.runPreflightChecks);
  const navigate = useSessionStore((s) => s.navigate);

  // Track hardware profile version to re-trigger checks on hotplug
  const hwProfile = useHardwareStore((s) => s.profile);

  // Track task selection to re-trigger checks when task changes
  const selectedCollection = useTaskStore((s) => s.selectedCollection);

  const isRunning = useRef(false);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const runChecks = useCallback(async () => {
    if (isRunning.current) return;
    isRunning.current = true;
    try {
      await runPreflightChecks();
    } finally {
      isRunning.current = false;
    }
  }, [runPreflightChecks]);

  // Run checks on mount and set up 5-second polling
  useEffect(() => {
    runChecks();
    intervalRef.current = setInterval(runChecks, REFRESH_INTERVAL_MS);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [runChecks]);

  // Re-run checks when hardware profile changes (hotplug events)
  useEffect(() => {
    if (hwProfile) {
      runChecks();
    }
  }, [hwProfile, runChecks]);

  // Re-run checks when selected task changes
  useEffect(() => {
    runChecks();
  }, [selectedCollection, runChecks]);

  const hasChecks = checks.length > 0;

  return (
    <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-border">
        <div className="flex items-center gap-3">
          <span className="text-sm font-medium">Pre-flight Checks</span>
          {hasChecks && <CheckSummary checks={checks} />}
        </div>

        <button
          type="button"
          onClick={runChecks}
          disabled={isRunning.current}
          className="inline-flex items-center gap-1.5 rounded border border-border px-2 py-1 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
        >
          <RefreshCw className="size-3" />
          Refresh
        </button>
      </div>

      {/* Check items */}
      <div className="divide-y divide-border/50">
        {hasChecks ? (
          checks.map((check) => (
            <CheckItem key={check.id} check={check} navigate={navigate} />
          ))
        ) : (
          <div className="px-4 py-3 text-sm text-muted-foreground">
            Running checks...
          </div>
        )}
      </div>
    </div>
  );
}
