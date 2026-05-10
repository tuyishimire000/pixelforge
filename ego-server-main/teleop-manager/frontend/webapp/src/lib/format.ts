// Human-readable formatting utilities.

/** Display labels for task type slugs. */
export const TASK_TYPE_LABELS: Record<string, string> = {
  data_collection: "Data Collection",
  model_eval: "Model Eval",
  dagger: "DAgger",
  qc_review: "QC Review",
};

/**
 * Format a date as relative time ("3m ago", "2h ago", "3d ago").
 * Returns full date string for >30 days.
 */
export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const diff = Date.now() - new Date(iso).getTime();
  const seconds = Math.floor(diff / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

/**
 * Format a full date for tooltip display.
 */
export function fullDate(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-US", {
    month: "short", day: "numeric", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  });
}

/**
 * Format bytes to a human-readable string (e.g., "45.2 MB").
 */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(
    Math.floor(Math.log(bytes) / Math.log(1024)),
    units.length - 1
  );
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}

/**
 * Format bytes-per-second to a human-readable speed string (e.g., "12.5 MB/s").
 */
export function formatSpeed(bps: number | null | undefined): string {
  if (bps === null || bps === undefined || bps === 0) return "-";
  return `${formatBytes(bps)}/s`;
}

/**
 * Format seconds to a human-readable duration string (e.g., "1m 23s", "2h 5m").
 */
export function formatDuration(secs: number | null | undefined): string {
  if (secs === null || secs === undefined || secs <= 0) return "-";
  if (secs < 60) return `${Math.round(secs)}s`;
  const minutes = Math.floor(secs / 60);
  const remainingSecs = Math.round(secs % 60);
  if (minutes < 60) return `${minutes}m ${remainingSecs}s`;
  const hours = Math.floor(minutes / 60);
  const remainingMins = minutes % 60;
  return `${hours}h ${remainingMins}m`;
}
