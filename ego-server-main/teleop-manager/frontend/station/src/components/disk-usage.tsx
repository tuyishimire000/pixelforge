/**
 * Disk usage monitor component for the sidebar.
 *
 * Polls disk usage every 30 seconds via the get_disk_usage Tauri command.
 * Shows a color-coded progress bar with warning/critical thresholds:
 *   - Green:  < 70%
 *   - Yellow: 70-89%
 *   - Orange: 90-94% (warning)
 *   - Red:    >= 95% (critical)
 */

import { useEffect, useState } from "react";
import { commands, type DiskStatus } from "@/lib/tauri";
import { HardDrive } from "lucide-react";
import { cn } from "@/lib/utils";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { usePageVisible } from "@/hooks/usePageVisible";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatBytes(bytes: number): string {
  if (bytes >= 1e12) return `${(bytes / 1e12).toFixed(1)} TB`;
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${bytes} B`;
}

function getBarColor(percent: number): string {
  if (percent >= 95) return "bg-destructive";
  if (percent >= 90) return "bg-orange-500";
  if (percent >= 70) return "bg-yellow-500";
  return "bg-emerald-500";
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

const POLL_INTERVAL_MS = 30_000;

export function DiskUsage() {
  const [status, setStatus] = useState<DiskStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [recordingPath, setRecordingPath] = useState<string | null>(null);
  const visible = usePageVisible();

  // Fetch the recording path once on mount
  useEffect(() => {
    commands.getRecordingPath().then(setRecordingPath).catch(() => {
      setError("Unable to resolve recording path");
    });
  }, []);

  // Poll disk usage once we have the path (pauses when tab is hidden)
  useEffect(() => {
    if (!recordingPath || !visible) return;
    let mounted = true;

    async function fetchDiskUsage() {
      try {
        const result = await commands.getDiskUsage(recordingPath!);
        if (mounted) {
          setStatus(result);
          setError(null);
        }
      } catch {
        if (mounted) {
          setError("Unable to read disk");
        }
      }
    }

    // Fetch immediately when becoming visible
    fetchDiskUsage();

    // Then poll every 30 seconds
    const interval = setInterval(fetchDiskUsage, POLL_INTERVAL_MS);

    return () => {
      mounted = false;
      clearInterval(interval);
    };
  }, [recordingPath, visible]);

  const usedBytes = status
    ? status.total_bytes - status.available_bytes
    : 0;

  return (
    <div className="backdrop-blur-sm bg-card rounded-lg border border-border p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center gap-2">
        <HardDrive className="size-4 text-muted-foreground" />
        <span className="text-sm font-medium">Disk Usage</span>
      </div>

      {error ? (
        <p className="text-xs text-muted-foreground">{error}</p>
      ) : status ? (
        <>
          {/* Progress bar */}
          <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
            <div
              className={cn(
                "h-full rounded-full transition-all duration-500",
                getBarColor(status.used_percent)
              )}
              style={{ width: `${Math.min(status.used_percent, 100)}%` }}
            />
          </div>

          {/* Usage text */}
          <p className="text-xs font-mono text-foreground">
            {formatBytes(usedBytes)} / {formatBytes(status.total_bytes)}{" "}
            ({status.used_percent.toFixed(1)}%)
          </p>

          {/* Available space */}
          <p className="text-[11px] text-muted-foreground">
            {formatBytes(status.available_bytes)} available
          </p>

          {/* Warning badge */}
          {status.warning && !status.critical && (
            <Alert variant="warning">
              <AlertDescription>Low disk space</AlertDescription>
            </Alert>
          )}

          {/* Critical alert */}
          {status.critical && (
            <Alert variant="error">
              <AlertDescription className="font-bold">Disk nearly full!</AlertDescription>
            </Alert>
          )}
        </>
      ) : (
        <p className="text-xs text-muted-foreground">Loading...</p>
      )}
    </div>
  );
}
