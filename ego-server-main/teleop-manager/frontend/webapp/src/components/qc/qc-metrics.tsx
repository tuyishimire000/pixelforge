// Extracted QC metric display components and status helpers.

import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import type { QcResult, QcStatus, QcMetricStats, QcCollectionStats } from "@/lib/types";
import { QC_TRANSITIONS } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
  Activity,
  Target,
  Film,
  Snowflake,
  FileCheck,
  Zap,
  Move,
  Pause,
  MonitorCheck,
  Clock,
  ArrowRight,
  Camera,
} from "lucide-react";

// ---- Status helpers ----

type MetricStatus = "good" | "warn" | "bad" | "neutral";

export function getHzStatus(val: number | null): MetricStatus {
  if (val == null) return "neutral";
  if (val < 15 || val > 120) return "bad";
  if (val < 25) return "warn";
  return "good";
}

export function getAlignmentStatus(val: number | null): MetricStatus {
  if (val == null) return "neutral";
  if (val >= 0.9) return "good";
  if (val >= 0.8) return "warn";
  return "bad";
}

export function getCountStatus(val: number | null): MetricStatus {
  if (val == null) return "neutral";
  if (val === 0) return "good";
  if (val <= 3) return "warn";
  return "bad";
}

export function getJerkStatus(
  val: number | null,
  stats: QcMetricStats | null | undefined,
): MetricStatus {
  if (val == null) return "neutral";
  if (stats?.mean != null && stats?.std != null && stats.std > 0) {
    const z = Math.abs(val - stats.mean) / stats.std;
    if (z > 3) return "bad";
    if (z > 1.6) return "warn";
    return "good";
  }
  return "good";
}

export function getActionMagnitudeStatus(
  val: number | null,
  stats: QcMetricStats | null | undefined,
): MetricStatus {
  if (val == null) return "neutral";
  if (stats?.mean != null && stats?.std != null && stats.std > 0) {
    const z = Math.abs(val - stats.mean) / stats.std;
    if (z > 3) return "bad";
    if (z > 1.6) return "warn";
    return "good";
  }
  return "good";
}

export function getIdleStatus(
  idleCount: number | null,
  totalFrames: number | null,
): MetricStatus {
  if (idleCount == null || totalFrames == null || totalFrames === 0) return "neutral";
  const pct = idleCount / totalFrames;
  if (pct > 0.5) return "bad";
  if (pct > 0.3) return "warn";
  return "good";
}

export function getVideoAlignStatus(val: boolean | null): MetricStatus {
  if (val == null) return "neutral";
  return val ? "good" : "bad";
}

export function getDurationStatus(
  durationSecs: number | null,
  stats: QcMetricStats | null | undefined,
): { status: MetricStatus; zscore: number | null } {
  if (durationSecs == null || !stats?.mean || !stats?.std || stats.std === 0) {
    return { status: "neutral", zscore: null };
  }
  const z = (durationSecs - stats.mean) / stats.std;
  const absZ = Math.abs(z);
  if (absZ > 3) return { status: "bad", zscore: z };
  if (absZ > 2) return { status: "warn", zscore: z };
  return { status: "good", zscore: z };
}

export function formatAvg(stats: QcMetricStats | null | undefined): string | undefined {
  if (!stats?.mean) return undefined;
  return `Avg: ${stats.mean.toFixed(1)}`;
}

// ---- Transition helpers ----

export function canTransition(from: QcStatus, to: QcStatus): boolean {
  return QC_TRANSITIONS[from]?.includes(to) ?? false;
}

export function getApproveTarget(current: QcStatus): QcStatus | null {
  if (canTransition(current, "approved")) return "approved";
  return null;
}

export function getRejectTarget(current: QcStatus): QcStatus | null {
  if (canTransition(current, "rejected")) return "rejected";
  return null;
}

// ---- Components ----

export function MetricCard({
  title,
  value,
  icon: Icon,
  status,
  subtext,
}: {
  title: string;
  value: string;
  icon: React.ComponentType<{ className?: string }>;
  status: MetricStatus;
  subtext?: string;
}) {
  const statusColor = {
    good: "text-success",
    warn: "text-warning",
    bad: "text-destructive",
    neutral: "text-muted-foreground",
  }[status];

  return (
    <Card className="py-3 gap-2">
      <CardHeader className="pb-0 px-4">
        <div className="flex items-center justify-between">
          <CardTitle className="text-xs font-sans font-medium text-muted-foreground uppercase tracking-wider">
            {title}
          </CardTitle>
          <Icon className={cn("size-3.5", statusColor)} />
        </div>
      </CardHeader>
      <CardContent className="px-4">
        <span className={cn("text-lg font-mono font-semibold tabular-nums", statusColor)}>
          {value}
        </span>
        {subtext && (
          <span className="block text-[10px] text-muted-foreground mt-0.5">
            {subtext}
          </span>
        )}
      </CardContent>
    </Card>
  );
}

export function StateDeviation({
  label,
  state,
  meanState,
}: {
  label: string;
  state: number[] | null;
  meanState: number[] | null;
}) {
  if (!state) return null;

  let deviation: number | null = null;
  if (meanState && state.length === meanState.length) {
    const sumSq = state.reduce(
      (acc, v, i) => acc + (v - meanState[i]!) ** 2,
      0,
    );
    deviation = Math.sqrt(sumSq);
  }

  return (
    <div className="flex items-center gap-2 text-xs">
      <ArrowRight className="size-3 text-muted-foreground" />
      <span className="text-muted-foreground">{label}:</span>
      <span className="font-mono tabular-nums">
        [{state.slice(0, 4).map((v) => v.toFixed(2)).join(", ")}
        {state.length > 4 ? ", ..." : ""}]
      </span>
      {deviation != null && (
        <Badge
          variant="inline"
          className={cn(
            deviation > 1 ? "bg-warning-soft text-warning" : "bg-muted text-muted-foreground",
          )}
        >
          d={deviation.toFixed(2)}
        </Badge>
      )}
    </div>
  );
}

export function QcMetricsPanel({
  qcResult,
  collectionStats,
  notes,
  onNotesChange,
}: {
  qcResult: QcResult;
  collectionStats: QcCollectionStats | null | undefined;
  notes: string;
  onNotesChange: (value: string) => void;
}) {
  const durationInfo = getDurationStatus(
    qcResult.duration_secs,
    collectionStats?.duration_secs,
  );

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-3">
        <MetricCard
          title="Sample Rate"
          value={qcResult.hz_variance != null ? `${qcResult.hz_variance.toFixed(1)} Hz` : "--"}
          icon={Activity}
          status={getHzStatus(qcResult.hz_variance)}
          subtext={formatAvg(collectionStats?.hz_variance)}
        />
        <MetricCard
          title="Alignment"
          value={
            qcResult.alignment_score != null
              ? `${(qcResult.alignment_score * 100).toFixed(1)}%`
              : "--"
          }
          icon={Target}
          status={getAlignmentStatus(qcResult.alignment_score)}
          subtext={formatAvg(collectionStats?.alignment_score)}
        />
        <MetricCard
          title="Dropped Frames"
          value={qcResult.dropped_frames != null ? String(qcResult.dropped_frames) : "--"}
          icon={Film}
          status={getCountStatus(qcResult.dropped_frames)}
          subtext={formatAvg(collectionStats?.dropped_frames)}
        />
        <MetricCard
          title="Frozen Frames"
          value={
            qcResult.frozen_frame_count != null
              ? String(qcResult.frozen_frame_count)
              : "--"
          }
          icon={Snowflake}
          status={getCountStatus(qcResult.frozen_frame_count)}
          subtext={formatAvg(collectionStats?.frozen_frame_count)}
        />
        <MetricCard
          title="Mean Jerk"
          value={qcResult.mean_jerk != null ? qcResult.mean_jerk.toFixed(1) : "--"}
          icon={Zap}
          status={getJerkStatus(qcResult.mean_jerk, collectionStats?.mean_jerk)}
          subtext={formatAvg(collectionStats?.mean_jerk)}
        />
        <MetricCard
          title="Action Magnitude"
          value={qcResult.mean_action_norm != null ? qcResult.mean_action_norm.toFixed(2) : "--"}
          icon={Move}
          status={getActionMagnitudeStatus(qcResult.mean_action_norm, collectionStats?.mean_action_norm)}
          subtext={formatAvg(collectionStats?.mean_action_norm)}
        />
        <MetricCard
          title="Idle Frames"
          value={qcResult.idle_frame_count != null ? String(qcResult.idle_frame_count) : "--"}
          icon={Pause}
          status={getIdleStatus(
            qcResult.idle_frame_count,
            qcResult.parquet_frame_count,
          )}
          subtext={formatAvg(collectionStats?.idle_frame_count)}
        />
        <MetricCard
          title="Video Aligned"
          value={
            qcResult.video_frame_aligned == null
              ? "--"
              : qcResult.video_frame_aligned
                ? "Yes"
                : "No"
          }
          icon={MonitorCheck}
          status={getVideoAlignStatus(qcResult.video_frame_aligned)}
          subtext={
            qcResult.video_frame_count != null && qcResult.parquet_frame_count != null
              ? `V:${qcResult.video_frame_count} P:${qcResult.parquet_frame_count}`
              : undefined
          }
        />
        <MetricCard
          title="Duration"
          value={
            qcResult.duration_secs != null
              ? `${qcResult.duration_secs.toFixed(1)}s`
              : "--"
          }
          icon={Clock}
          status={durationInfo.status}
          subtext={
            durationInfo.zscore != null
              ? `z=${durationInfo.zscore.toFixed(1)}`
              : formatAvg(collectionStats?.duration_secs)
          }
        />
      </div>

      {/* Manifest badge */}
      <div className="flex items-center gap-2">
        <FileCheck className="size-4 text-muted-foreground" />
        <span className="text-sm text-muted-foreground">Manifest:</span>
        {qcResult.manifest_verified == null ? (
          <Badge variant="inline" className="bg-muted text-muted-foreground">
            Unknown
          </Badge>
        ) : qcResult.manifest_verified ? (
          <Badge variant="inline" className="bg-success-soft text-success">
            Verified
          </Badge>
        ) : (
          <Badge variant="inline" className="bg-destructive-soft text-destructive">
            Failed
          </Badge>
        )}
      </div>

      {/* Camera Equipment */}
      {qcResult.camera_config && qcResult.camera_config.length > 0 && (
        <div className="space-y-1 border-t border-border pt-2">
          <div className="flex items-center gap-1.5">
            <Camera className="size-3.5 text-muted-foreground" />
            <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
              Equipment
            </span>
          </div>
          <div className="grid grid-cols-1 gap-1">
            {qcResult.camera_config.map((cam, i) => (
              <div key={i} className="flex items-baseline justify-between text-xs">
                <span className="font-mono text-foreground">{cam.role as string}</span>
                <span className="text-muted-foreground">
                  {cam.type as string ?? "unknown"}
                  {cam.width && cam.height ? ` · ${cam.width}×${cam.height}` : ""}
                  {cam.fps ? ` @ ${cam.fps}fps` : ""}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Start/End State */}
      {(qcResult.start_state || qcResult.end_state) && (
        <div className="space-y-1 border-t border-border pt-2">
          <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
            Start / End State
          </span>
          <StateDeviation
            label="Start"
            state={qcResult.start_state}
            meanState={collectionStats?.mean_start_state ?? null}
          />
          <StateDeviation
            label="End"
            state={qcResult.end_state}
            meanState={collectionStats?.mean_end_state ?? null}
          />
        </div>
      )}

      {/* Reviewer notes */}
      <div className="space-y-1.5">
        <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
          Reviewer Notes
        </label>
        <Textarea
          placeholder="Add notes about this review..."
          defaultValue={notes}
          onChange={(e) => onNotesChange(e.target.value)}
          className="min-h-24"
        />
      </div>
    </div>
  );
}
