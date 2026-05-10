/**
 * Dashboard page — operator launchpad with hardware overview,
 * collection progress, and throughput stats.
 *
 * Session controls have been moved to the task detail panel —
 * operators must review task details before starting a session.
 *
 * All data sources are local (Tauri commands + Zustand stores).
 * No backend API changes required.
 */

import { useState, useEffect, useCallback, useMemo } from "react";
import { useShallow } from "zustand/react/shallow";
import { useSessionStore } from "@/stores/sessionStore";
import { useTaskStore } from "@/stores/taskStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import {
  useUploadStore,
  selectPending,
  selectUploading,
  selectCompleted,
  selectFailed,
  selectTotalBytesQueued,
  selectTotalBytesTransferred,
} from "@/stores/uploadStore";
import { cn } from "@/lib/utils";
import { LeaseBanner } from "@/components/lease-banner";
import { RobotMonitor } from "@/components/robot-monitor";
import { TokenExpiryBanner } from "@/components/token-expiry-banner";
import { LogViewer } from "@/components/log-viewer";
import { PriorityBadge } from "@/components/priority-badge";
import {
  Cpu,
  Timer,
  ChevronDown,
  ChevronRight,
  ScrollText,
  Camera,
  Wifi,
  Stethoscope,
  RefreshCw,
  Settings,
  Film,
  Clock,
  Check,
  X,
  AlertTriangle,
  Minus,
  Upload,
  RotateCcw,
  ShieldCheck,
  Loader2,
  WifiOff,
} from "lucide-react";
import type { CollectionResponse, TaskResponse, EpisodeRecord, HardwareProfile, QcTaskSummary } from "@/lib/tauri";
import { commands, getActiveCameraRoles } from "@/lib/tauri";
import { computeHardwareChecks } from "@/lib/hardware-checks";
import type { CheckSeverity } from "@/lib/hardware-checks";

// ---------------------------------------------------------------------------
// Status ordering + helpers
// ---------------------------------------------------------------------------

const STATUS_ORDER: Record<string, number> = {
  in_progress: 0,
  pending: 1,
  completed: 2,
};

const TASK_TYPE_LABELS: Record<string, string> = {
  data_collection: "Collection",
  model_eval: "Eval",
  dagger: "DAgger",
  qc_review: "QC Review",
};

const STATUS_COLORS: Record<string, string> = {
  in_progress: "bg-blue-500",
  pending: "bg-muted-foreground/40",
  completed: "bg-emerald-500",
};

function formatRelativeDate(dateStr: string): { text: string; overdue: boolean } {
  const date = new Date(dateStr);
  const now = new Date();
  const diffMs = date.getTime() - now.getTime();
  const diffDays = Math.ceil(diffMs / (1000 * 60 * 60 * 24));

  if (diffDays < 0) return { text: `${Math.abs(diffDays)}d overdue`, overdue: true };
  if (diffDays === 0) return { text: "Today", overdue: false };
  if (diffDays === 1) return { text: "Tomorrow", overdue: false };
  if (diffDays <= 7) return { text: `${diffDays}d`, overdue: false };
  return { text: date.toLocaleDateString(undefined, { month: "short", day: "numeric" }), overdue: false };
}

type HwCompat =
  | { level: "match"; label: string }
  | { level: "partial"; label: string; reason: string }
  | { level: "mismatch"; label: string; reason: string }
  | { level: "unknown" };

function checkHardwareCompat(
  taskDetail: TaskResponse | undefined,
  profile: HardwareProfile | null,
): HwCompat {
  const cfg = taskDetail?.robot_config;
  if (!cfg || typeof cfg !== "object" || Array.isArray(cfg)) return { level: "unknown" };
  const obj = cfg as Record<string, unknown>;
  const requiredType = typeof obj.robot_type === "string" ? obj.robot_type : null;
  const requiredPlatform = typeof obj.arm_platform === "string" ? obj.arm_platform : null;
  if (!requiredType) return { level: "unknown" };
  if (!profile) return { level: "unknown" };

  const stationType = profile.inferred_robot_type ?? null;
  const stationPlatform = profile.arm_platform ?? null;

  // Robot type mismatch is a hard incompatibility
  if (stationType && stationType !== requiredType) {
    const need = requiredType === "bimanual" ? "Bimanual" : "Single Arm";
    return { level: "mismatch", label: need, reason: `Needs ${need.toLowerCase()}` };
  }

  // Robot type matches — check platform
  if (requiredPlatform && stationPlatform && stationPlatform !== requiredPlatform) {
    return { level: "partial", label: requiredPlatform, reason: `Needs ${requiredPlatform}` };
  }

  // Everything we can check matches
  const label = requiredPlatform ?? (requiredType === "bimanual" ? "Bimanual" : "Single Arm");
  return { level: "match", label };
}

// ---------------------------------------------------------------------------
// Collection table
// ---------------------------------------------------------------------------

function CollectionTable({
  collections,
  taskDetails,
  profile,
  onSelect,
}: {
  collections: CollectionResponse[];
  taskDetails: Record<string, TaskResponse>;
  profile: HardwareProfile | null;
  onSelect: (collection: CollectionResponse) => void;
}) {
  const sorted = useMemo(() => {
    return [...collections].sort((a, b) => {
      const sa = STATUS_ORDER[a.status] ?? 1;
      const sb = STATUS_ORDER[b.status] ?? 1;
      if (sa !== sb) return sa - sb;
      if (b.priority !== a.priority) return b.priority - a.priority;
      if (a.due_date && b.due_date) return a.due_date.localeCompare(b.due_date);
      if (a.due_date) return -1;
      if (b.due_date) return 1;
      return 0;
    });
  }, [collections]);

  return (
    <div className="w-full">
      {/* Header */}
      <div className="grid grid-cols-[16px_1fr_64px_100px_140px_20px_80px] gap-3 px-3 py-2 text-[10px] font-medium uppercase tracking-wider text-muted-foreground/60 select-none">
        <span />
        <span>Name</span>
        <span>Type</span>
        <span>Hardware</span>
        <span>Progress</span>
        <span />
        <span className="text-right">Due</span>
      </div>

      {/* Rows */}
      <div className="divide-y divide-border/50">
        {sorted.map((c) => {
          const td = taskDetails[c.task_id];
          const isEval = c.target_trials != null && c.target_trials > 0;
          const completed = isEval ? (c.completed_trials ?? 0) : c.completed_episodes;
          const target = isEval ? (c.target_trials ?? 0) : c.target_episodes;
          const pct = target > 0 ? Math.round((completed / target) * 100) : 0;
          const displayName = c.name ?? c.dataset_name ?? "Untitled";
          const taskType = td?.task_type ?? "data_collection";
          const compat = checkHardwareCompat(td, profile);
          const due = c.due_date ? formatRelativeDate(c.due_date) : null;

          return (
            <button
              key={c.id}
              type="button"
              onClick={() => onSelect(c)}
              className="grid grid-cols-[16px_1fr_64px_100px_140px_20px_80px] gap-3 items-center px-3 h-10 w-full text-left hover:bg-accent/40 transition-colors group"
            >
              {/* Status dot */}
              <div className="flex justify-center">
                <div className={cn("size-2 rounded-full", STATUS_COLORS[c.status] ?? "bg-muted-foreground/40")} />
              </div>

              {/* Name */}
              <span className="text-sm truncate pr-2 flex items-center gap-1.5">
                {displayName}
              </span>

              {/* Type badge */}
              <span
                className={cn(
                  "inline-flex items-center justify-center rounded px-1.5 py-0.5 text-[10px] font-medium w-fit border",
                  taskType === "model_eval" && "bg-violet-500/10 text-violet-500 border-violet-500/20",
                  taskType === "dagger" && "bg-amber-500/10 text-amber-500 border-amber-500/20",
                  taskType === "qc_review" && "bg-rose-500/10 text-rose-500 border-rose-500/20",
                  taskType === "data_collection" && "bg-blue-500/10 text-blue-500 border-blue-500/20",
                )}
              >
                {TASK_TYPE_LABELS[taskType] ?? taskType}
              </span>

              {/* Hardware compat */}
              {compat.level === "unknown" ? (
                <span className="flex items-center gap-1 text-[11px] text-muted-foreground/50 truncate">
                  <Minus className="size-3 shrink-0" />
                  <span className="truncate">—</span>
                </span>
              ) : compat.level === "match" ? (
                <span className="flex items-center gap-1 text-[11px] text-emerald-500 truncate" title="Compatible">
                  <Check className="size-3 shrink-0" />
                  <span className="truncate">{compat.label}</span>
                </span>
              ) : compat.level === "partial" ? (
                <span className="flex items-center gap-1 text-[11px] text-yellow-500 truncate" title={compat.reason}>
                  <AlertTriangle className="size-3 shrink-0" />
                  <span className="truncate">{compat.label}</span>
                </span>
              ) : (
                <span className="flex items-center gap-1 text-[11px] text-red-500 truncate" title={compat.reason}>
                  <X className="size-3 shrink-0" />
                  <span className="truncate">{compat.label}</span>
                </span>
              )}

              {/* Progress */}
              <div className="flex items-center gap-2">
                <div className="flex-1 h-1.5 rounded-full bg-muted overflow-hidden">
                  <div
                    className={cn(
                      "h-full rounded-full transition-all",
                      pct >= 100 ? "bg-emerald-500" : "bg-blue-500",
                    )}
                    style={{ width: `${Math.min(pct, 100)}%` }}
                  />
                </div>
                <span className="text-[11px] font-mono text-muted-foreground tabular-nums w-[52px] text-right">
                  {completed}/{target}
                </span>
              </div>

              {/* Priority */}
              <div className="flex justify-center">
                <PriorityBadge priority={c.priority} showLabel={false} />
              </div>

              {/* Due date */}
              <span
                className={cn(
                  "text-[11px] font-mono text-right tabular-nums",
                  due?.overdue ? "text-red-500 font-medium" : "text-muted-foreground",
                )}
              >
                {due?.text ?? "—"}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Today's stats
// ---------------------------------------------------------------------------

function TodayStats({ episodes }: { episodes: EpisodeRecord[] }) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const todayEpisodes = episodes.filter(
    (e) => new Date(e.created_at) >= today,
  );
  const totalDuration = todayEpisodes.reduce(
    (sum, e) => sum + e.duration_secs,
    0,
  );
  const avgDuration =
    todayEpisodes.length > 0 ? totalDuration / todayEpisodes.length : 0;

  const formatDuration = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = Math.floor(secs % 60);
    if (m > 0) return `${m}m ${s}s`;
    return `${s}s`;
  };

  // Upload stats
  const pending = useUploadStore(useShallow(selectPending));
  const uploading = useUploadStore(useShallow(selectUploading));
  const completed = useUploadStore(useShallow(selectCompleted));
  const failed = useUploadStore(useShallow(selectFailed));
  const totalBytes = useUploadStore(selectTotalBytesQueued);
  const transferredBytes = useUploadStore(selectTotalBytesTransferred);
  const retryAll = useUploadStore((s) => s.retryAllFailed);

  const [retrying, setRetrying] = useState(false);

  // QC stats
  const [qcSummaries, setQcSummaries] = useState<QcTaskSummary[] | null>(null);
  const [qcError, setQcError] = useState(false);
  const [qcLoading, setQcLoading] = useState(true);

  const fetchQcSummary = useCallback(async () => {
    try {
      const data = await commands.getQcTaskSummary();
      setQcSummaries(data);
      setQcError(false);
    } catch {
      setQcError(true);
    } finally {
      setQcLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchQcSummary();
    const interval = setInterval(fetchQcSummary, 60_000);
    return () => clearInterval(interval);
  }, [fetchQcSummary]);

  const qcTotals = useMemo(() => {
    if (!qcSummaries || qcSummaries.length === 0) return null;
    const t = { humanReviewed: 0, approved: 0, flagged: 0, rejected: 0, needsAttention: 0 };
    for (const s of qcSummaries) {
      t.humanReviewed += s.human_reviewed;
      t.approved += s.approved_count;
      t.flagged += s.flagged_count;
      t.rejected += s.rejected_count;
      t.needsAttention += s.needs_attention;
    }
    return t;
  }, [qcSummaries]);

  const passRate = qcTotals && qcTotals.humanReviewed > 0
    ? Math.round((qcTotals.approved / qcTotals.humanReviewed) * 100)
    : null;

  const formatBytes = (bytes: number) => {
    if (bytes === 0) return "0 B";
    const k = 1024;
    const sizes = ["B", "KB", "MB", "GB"];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i]}`;
  };

  const progressPct = totalBytes > 0 ? Math.round((transferredBytes / totalBytes) * 100) : 0;

  const handleRetry = async () => {
    setRetrying(true);
    try {
      await retryAll();
    } finally {
      setRetrying(false);
    }
  };

  return (
    <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-4">
      {/* Episode stats */}
      <div>
        <h3 className="text-sm font-medium mb-3">Today</h3>
        <div className="grid grid-cols-3 gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-1.5 text-muted-foreground">
              <Film className="size-3.5" />
              <span className="text-[11px]">Episodes</span>
            </div>
            <p className="text-lg font-mono font-semibold">
              {todayEpisodes.length}
            </p>
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1.5 text-muted-foreground">
              <Clock className="size-3.5" />
              <span className="text-[11px]">Total Time</span>
            </div>
            <p className="text-lg font-mono font-semibold">
              {formatDuration(totalDuration)}
            </p>
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1.5 text-muted-foreground">
              <Timer className="size-3.5" />
              <span className="text-[11px]">Avg Length</span>
            </div>
            <p className="text-lg font-mono font-semibold">
              {formatDuration(avgDuration)}
            </p>
          </div>
        </div>
      </div>

      {/* Upload stats */}
      <div className="border-t border-border pt-4">
        <div className="flex items-center gap-2 mb-3">
          <Upload className="size-3.5 text-muted-foreground" />
          <span className="text-sm font-medium">Uploads</span>
        </div>
        <div className="grid grid-cols-4 gap-4">
          <div className="space-y-0.5">
            <p className="text-[11px] text-muted-foreground">Pending</p>
            <p className="text-lg font-mono font-semibold">{pending.length}</p>
          </div>
          <div className="space-y-0.5">
            <p className="text-[11px] text-muted-foreground">Uploading</p>
            <p className="text-lg font-mono font-semibold">{uploading.length}</p>
          </div>
          <div className="space-y-0.5">
            <p className="text-[11px] text-muted-foreground">Completed</p>
            <p className="text-lg font-mono font-semibold text-emerald-500">{completed.length}</p>
          </div>
          <div className="space-y-0.5">
            <p className="text-[11px] text-muted-foreground">Failed</p>
            <div className="flex items-center gap-2">
              <p className={cn("text-lg font-mono font-semibold", failed.length > 0 && "text-red-500")}>
                {failed.length}
              </p>
              {failed.length > 0 && (
                <button
                  type="button"
                  onClick={handleRetry}
                  disabled={retrying}
                  className="inline-flex items-center gap-1 rounded border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
                >
                  <RotateCcw className={cn("size-3", retrying && "animate-spin")} />
                  Retry
                </button>
              )}
            </div>
          </div>
        </div>
        {uploading.length > 0 && totalBytes > 0 && (
          <div className="mt-3 space-y-1">
            <div className="flex items-center justify-between text-[10px] text-muted-foreground">
              <span>{formatBytes(transferredBytes)} / {formatBytes(totalBytes)}</span>
              <span>{progressPct}%</span>
            </div>
            <div className="h-1.5 rounded-full bg-muted overflow-hidden">
              <div
                className="h-full rounded-full bg-blue-500 transition-all"
                style={{ width: `${Math.min(progressPct, 100)}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* QC stats */}
      <div className="border-t border-border pt-4">
        <div className="flex items-center gap-2 mb-3">
          <ShieldCheck className="size-3.5 text-muted-foreground" />
          <span className="text-sm font-medium">Quality Control</span>
        </div>

        {qcLoading && !qcSummaries && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground py-2">
            <Loader2 className="size-3.5 animate-spin" />
            Loading...
          </div>
        )}

        {qcError && !qcSummaries && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground/60 py-2">
            <WifiOff className="size-3.5" />
            QC data unavailable
          </div>
        )}

        {qcTotals && (
          <>
            <div className="grid grid-cols-4 gap-4">
              <div className="space-y-0.5">
                <p className="text-[11px] text-muted-foreground">Reviewed</p>
                <p className="text-lg font-mono font-semibold">{qcTotals.humanReviewed}</p>
              </div>
              <div className="space-y-0.5">
                <p className="text-[11px] text-muted-foreground">Pass Rate</p>
                <p className={cn(
                  "text-lg font-mono font-semibold",
                  passRate !== null && passRate >= 80 ? "text-emerald-500" : passRate !== null && passRate >= 50 ? "text-yellow-500" : "text-muted-foreground",
                )}>
                  {passRate !== null ? `${passRate}%` : "—"}
                </p>
              </div>
              <div className="space-y-0.5">
                <p className="text-[11px] text-muted-foreground">Approved</p>
                <p className="text-lg font-mono font-semibold text-emerald-500">{qcTotals.approved}</p>
              </div>
              <div className="space-y-0.5">
                <p className="text-[11px] text-muted-foreground">Flagged</p>
                <p className={cn("text-lg font-mono font-semibold", qcTotals.flagged > 0 && "text-yellow-500")}>
                  {qcTotals.flagged}
                </p>
              </div>
            </div>
            {qcTotals.needsAttention > 0 && (
              <div className="mt-3 flex items-center gap-1.5 text-xs text-yellow-500">
                <AlertTriangle className="size-3.5" />
                {qcTotals.needsAttention} episode{qcTotals.needsAttention !== 1 ? "s" : ""} need{qcTotals.needsAttention === 1 ? "s" : ""} attention
              </div>
            )}
          </>
        )}

        {!qcLoading && !qcError && qcSummaries && qcSummaries.length === 0 && (
          <p className="text-xs text-muted-foreground/60 py-2">No QC data yet</p>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Hardware status summary (compact version for dashboard)
// ---------------------------------------------------------------------------

function SeverityDot({ severity }: { severity: CheckSeverity }) {
  return (
    <div className={cn(
      "size-1.5 rounded-full shrink-0",
      severity === "ok" && "bg-emerald-500",
      severity === "warning" && "bg-yellow-500",
      severity === "error" && "bg-red-500",
    )} />
  );
}

function HardwareStatus() {
  const profile = useHardwareStore((s) => s.profile);
  const scan = useHardwareStore((s) => s.scan);
  const scanning = useHardwareStore((s) => s.scanning);
  const canDiagnostics = useHardwareStore((s) => s.canDiagnostics);
  const diagnoseCan = useHardwareStore((s) => s.diagnoseCan);
  const diagnosingCan = useHardwareStore((s) => s.diagnosingCan);
  const navigate = useSessionStore((s) => s.navigate);
  const [checkingAll, setCheckingAll] = useState(false);

  const checks = useMemo(
    () => computeHardwareChecks(profile, null, canDiagnostics),
    [profile, canDiagnostics],
  );
  const hasErrors = checks.some((c) => c.severity === "error");
  const canInterfaces = profile?.can_interfaces ?? [];
  const cameras = profile?.cameras ?? [];
  // Filter to only roles active for the current robot type to avoid showing
  // stale assignments from a previous config (e.g. bimanual → single_arm).
  const allAssignments = profile?.camera_assignments ?? {};
  const activeRoles = getActiveCameraRoles(profile?.inferred_robot_type ?? null, null);
  const assignments = Object.fromEntries(
    Object.entries(allAssignments).filter(([role]) => activeRoles.includes(role)),
  );
  const assignedDeviceIds = new Set(Object.values(assignments));
  const assignedCount = cameras.filter((c) => assignedDeviceIds.has(c.device_id)).length;
  const unassignedCameras = cameras.filter((c) => !assignedDeviceIds.has(c.device_id));
  const robotType = profile?.inferred_robot_type ?? "Unknown";
  const platform = profile?.arm_platform ?? null;
  const canUp = canInterfaces.filter((i) => i.state === "up").length;
  const lastScan = profile?.last_scan
    ? new Date(profile.last_scan).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : null;

  async function checkAllCan() {
    setCheckingAll(true);
    try {
      const upInterfaces = canInterfaces.filter((i) => i.state === "up");
      await Promise.all(upInterfaces.map((iface) => diagnoseCan(iface.name)));
    } finally {
      setCheckingAll(false);
    }
  }

  return (
    <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-5 space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Cpu className="size-4 text-muted-foreground" />
          <span className="text-sm font-medium">Hardware</span>
          {lastScan && (
            <span className="text-[10px] text-muted-foreground/60">
              scanned {lastScan}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          {canInterfaces.some((i) => i.state === "up") && (
            <button
              type="button"
              onClick={checkAllCan}
              disabled={checkingAll || Object.keys(diagnosingCan).length > 0}
              className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
            >
              <Stethoscope className={`size-3 ${checkingAll ? "animate-pulse" : ""}`} />
              Check
            </button>
          )}
          <button
            type="button"
            onClick={() => scan()}
            disabled={scanning}
            className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`size-3 ${scanning ? "animate-spin" : ""}`} />
            Rescan
          </button>
          <button
            type="button"
            onClick={() => navigate("settings")}
            className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
          >
            <Settings className="size-3" />
          </button>
        </div>
      </div>

      {/* Pre-flight checks */}
      <div className="space-y-1">
        {checks.map((check, i) => (
          <div key={i} className="flex items-center gap-2 py-0.5 text-xs">
            <SeverityDot severity={check.severity} />
            <span className="font-medium">{check.label}</span>
            {check.detail && (
              <span className="ml-auto text-muted-foreground text-[11px] truncate max-w-[220px]" title={check.detail}>
                {check.detail}
              </span>
            )}
          </div>
        ))}
      </div>

      {hasErrors && (
        <p className="text-[11px] text-muted-foreground/70 italic">
          Open a task to run guided setup
        </p>
      )}

      {!profile && (
        <p className="text-xs text-muted-foreground">
          No hardware profile loaded.
        </p>
      )}

      {profile && (
        <>
          {/* Robot summary row */}
          <div className="grid grid-cols-3 gap-4 text-xs">
            <div className="space-y-0.5">
              <p className="text-muted-foreground">Robot</p>
              <p className="font-medium capitalize">{robotType}</p>
            </div>
            <div className="space-y-0.5">
              <p className="text-muted-foreground">Platform</p>
              <p className="font-medium">{platform ?? "—"}</p>
            </div>
            <div className="space-y-0.5">
              <p className="text-muted-foreground">Setup</p>
              <p className={cn("font-medium", profile.setup_complete ? "text-emerald-500" : "text-yellow-500")}>
                {profile.setup_complete ? "Complete" : "Incomplete"}
              </p>
            </div>
          </div>

          {/* CAN interfaces */}
          {canInterfaces.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Wifi className="size-3" />
                <span>CAN Interfaces</span>
                <span className="ml-auto font-mono">{canUp}/{canInterfaces.length} up</span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                {canInterfaces.map((iface) => {
                  const isUp = iface.state === "up";
                  const role = [iface.arm_role, iface.device_role].filter(Boolean).join(" · ") || null;
                  return (
                    <div
                      key={iface.name}
                      className={cn(
                        "flex items-center gap-2 rounded-md border px-3 py-2 text-xs",
                        isUp ? "border-emerald-500/30 bg-emerald-500/5" : "border-border bg-muted/30",
                      )}
                    >
                      <div className={cn("size-1.5 rounded-full shrink-0", isUp ? "bg-emerald-500" : "bg-muted-foreground/40")} />
                      <div className="min-w-0 flex-1">
                        <p className="font-mono font-medium truncate">{iface.name}</p>
                        {role && <p className="text-[10px] text-muted-foreground capitalize">{role}</p>}
                      </div>
                      {iface.bitrate && (
                        <span className="text-[10px] text-muted-foreground font-mono shrink-0">
                          {(iface.bitrate / 1000)}k
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Cameras */}
          <div className="space-y-2">
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Camera className="size-3" />
              <span>Cameras</span>
              <span className="ml-auto font-mono">{assignedCount}/{cameras.length} assigned</span>
            </div>
            {cameras.length > 0 ? (
              <div className="grid grid-cols-2 gap-2">
                {Object.entries(assignments).map(([role, deviceId]) => {
                  const cam = cameras.find((c) => c.device_id === deviceId);
                  return (
                    <div
                      key={role}
                      className="flex items-center gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/5 px-3 py-2 text-xs"
                    >
                      <div className="size-1.5 rounded-full shrink-0 bg-emerald-500" />
                      <div className="min-w-0 flex-1">
                        <p className="font-medium truncate">{role}</p>
                        <p className="text-[10px] text-muted-foreground truncate">
                          {cam ? cam.name : deviceId}
                        </p>
                      </div>
                      {cam && (
                        <span className="text-[10px] text-muted-foreground font-mono shrink-0">
                          {cam.max_width}x{cam.max_height}
                        </span>
                      )}
                    </div>
                  );
                })}
                {unassignedCameras.map((cam) => (
                  <div
                    key={`unassigned-${cam.device_id}`}
                    className="flex items-center gap-2 rounded-md border border-border bg-muted/30 px-3 py-2 text-xs"
                  >
                    <div className="size-1.5 rounded-full shrink-0 bg-muted-foreground/40" />
                    <div className="min-w-0 flex-1">
                      <p className="font-medium truncate">Unassigned</p>
                      <p className="text-[10px] text-muted-foreground truncate">
                        {cam.name}
                      </p>
                    </div>
                    <span className="text-[10px] text-muted-foreground font-mono shrink-0">
                      {cam.max_width}x{cam.max_height}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground/70 italic">No cameras detected</p>
            )}
          </div>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Dashboard page
// ---------------------------------------------------------------------------

export function DashboardPage() {
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const navigate = useSessionStore((s) => s.navigate);
  const collections = useTaskStore((s) => s.collections);
  const fetchCollections = useTaskStore((s) => s.fetchCollections);
  const previewCollection = useTaskStore((s) => s.previewCollection);
  const taskDetails = useTaskStore((s) => s.taskDetails);
  const hwProfile = useHardwareStore((s) => s.profile);
  const isRunning = sessionStatus === "running";

  // All episodes for stats
  const [allEpisodes, setAllEpisodes] = useState<EpisodeRecord[]>([]);

  // Dataflow logs
  const [logsExpanded, setLogsExpanded] = useState(isRunning);
  useEffect(() => {
    if (isRunning) setLogsExpanded(true);
  }, [isRunning]);

  // Fetch collections on mount
  useEffect(() => {
    fetchCollections();
  }, [fetchCollections]);

  // Eagerly fetch task details for all collections (populates taskDetails cache)
  useEffect(() => {
    const cached = useTaskStore.getState().taskDetails;
    for (const c of collections) {
      if (!cached[c.task_id]) {
        commands.getTaskDetails(c.task_id).then((td) => {
          useTaskStore.setState((s) => ({
            taskDetails: { ...s.taskDetails, [c.task_id]: td },
          }));
        }).catch(() => {});
      }
    }
  }, [collections]);

  // Fetch all local episodes for stats
  useEffect(() => {
    commands
      .listLocalEpisodes()
      .then(setAllEpisodes)
      .catch(() => {});
  }, []);

  const handleCollectionSelect = useCallback(
    (collection: CollectionResponse) => {
      previewCollection(collection);
      navigate("tasks");
    },
    [previewCollection, navigate],
  );

  return (
    <div className="p-6 space-y-6">
      {/* Banners */}
      <TokenExpiryBanner />
      <LeaseBanner />

      {/* Top row: Hardware + Today side-by-side */}
      <div className="grid grid-cols-2 gap-6">
        <HardwareStatus />
        <TodayStats episodes={allEpisodes} />
      </div>

      {/* Motor health (visible when Dora session is connected) */}
      <RobotMonitor />

      {/* Collections table */}
      <div>
        <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-2">
          Assigned Collections
        </h2>
        {collections.length === 0 ? (
          <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-8 text-center">
            <p className="text-muted-foreground">No tasks assigned</p>
            <p className="text-muted-foreground/70 mt-1 text-sm">
              Ask your manager to assign a collection.
            </p>
          </div>
        ) : (
          <CollectionTable
            collections={collections}
            taskDetails={taskDetails}
            profile={hwProfile}
            onSelect={handleCollectionSelect}
          />
        )}
      </div>

      {/* Dataflow logs (collapsible) */}
      <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border overflow-hidden">
        <button
          type="button"
          onClick={() => setLogsExpanded(!logsExpanded)}
          className="w-full flex items-center gap-2 px-4 py-3 hover:bg-surface/50 transition-colors text-left"
        >
          {logsExpanded ? (
            <ChevronDown className="size-4 text-muted-foreground" />
          ) : (
            <ChevronRight className="size-4 text-muted-foreground" />
          )}
          <ScrollText className="size-4 text-muted-foreground" />
          <span className="text-sm font-medium">Dataflow Logs</span>
        </button>
        {logsExpanded && (
          <div className="h-[300px] border-t border-border">
            <LogViewer />
          </div>
        )}
      </div>
    </div>
  );
}
