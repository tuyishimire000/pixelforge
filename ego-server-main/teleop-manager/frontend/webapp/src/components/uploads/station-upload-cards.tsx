// Per-station upload summary cards with episode-vs-upload breakdown.

import { Cloud, CheckCircle2, Clock, AlertTriangle, Upload, HardDrive } from "lucide-react";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useUploadStationStats,
  type StationUploadStats,
} from "@/lib/api/uploads";

// ---- Props ----

interface StationUploadCardsProps {
  onSelectStation: (stationId: string) => void;
}

// ---- Component ----

export function StationUploadCards({
  onSelectStation,
}: StationUploadCardsProps) {
  const { data: stats, isLoading } = useUploadStationStats();

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-28 w-full" />
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {Array.from({ length: 2 }).map((_, i) => (
            <Skeleton key={i} className="h-44" />
          ))}
        </div>
      </div>
    );
  }

  if (!stats || stats.length === 0) {
    return (
      <Card>
        <CardContent className="flex flex-col items-center justify-center py-12 text-muted-foreground">
          <Cloud className="size-10 mb-3 opacity-40" />
          <p className="text-sm">No stations with data yet.</p>
        </CardContent>
      </Card>
    );
  }

  // Overall totals
  const totals = stats.reduce(
    (acc, s) => ({
      episodes: acc.episodes + s.completed_episodes,
      uploaded: acc.uploaded + s.uploads_completed,
      pending: acc.pending + s.uploads_pending + s.uploads_uploading,
      awaiting: acc.awaiting + s.awaiting_upload,
      failed: acc.failed + s.uploads_failed,
    }),
    { episodes: 0, uploaded: 0, pending: 0, awaiting: 0, failed: 0 }
  );

  const overallPct =
    totals.episodes > 0
      ? Math.round((totals.uploaded / totals.episodes) * 100)
      : 0;

  return (
    <div className="space-y-4">
      {/* Overall summary */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">All Stations</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            <Stat
              icon={<HardDrive className="size-3.5" />}
              label="episodes recorded"
              value={totals.episodes}
            />
            <Stat
              icon={<CheckCircle2 className="size-3.5 text-green-500" />}
              label="uploaded"
              value={totals.uploaded}
              className="text-green-600 dark:text-green-400"
            />
            <Stat
              icon={<Clock className="size-3.5 text-muted-foreground" />}
              label="awaiting upload"
              value={totals.awaiting}
            />
            <Stat
              icon={<Upload className="size-3.5 text-blue-500" />}
              label="in progress"
              value={totals.pending}
            />
            {totals.failed > 0 && (
              <Stat
                icon={<AlertTriangle className="size-3.5 text-destructive" />}
                label="failed"
                value={totals.failed}
                className="text-destructive font-medium"
              />
            )}
          </div>
          <div className="flex items-center gap-3">
            <div className="h-2 flex-1 rounded-full bg-muted overflow-hidden">
              <div
                className="h-full rounded-full bg-green-500 transition-all"
                style={{ width: `${overallPct}%` }}
              />
            </div>
            <span className="text-xs text-muted-foreground tabular-nums w-10 text-right">
              {overallPct}%
            </span>
          </div>
          <p className="text-xs text-muted-foreground">
            {totals.uploaded} of {totals.episodes} completed episodes uploaded
            across {stats.length} station{stats.length !== 1 ? "s" : ""}
          </p>
        </CardContent>
      </Card>

      {/* Per-station cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {stats
          .filter((s) => s.total_episodes > 0)
          .map((s) => (
            <StationCard
              key={s.station_id}
              stats={s}
              onClick={() => onSelectStation(s.station_id)}
            />
          ))}
      </div>
    </div>
  );
}

// ---- Station card ----

function StationCard({
  stats: s,
  onClick,
}: {
  stats: StationUploadStats;
  onClick: () => void;
}) {
  const uploadPct =
    s.completed_episodes > 0
      ? Math.round((s.uploads_completed / s.completed_episodes) * 100)
      : 0;

  const hasIssues = s.uploads_failed > 0 || s.awaiting_upload > 20;

  return (
    <Card
      className="cursor-pointer transition-colors hover:border-foreground/20"
      onClick={onClick}
    >
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          {hasIssues && (
            <AlertTriangle className="size-4 text-destructive" />
          )}
          {s.station_name}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid grid-cols-2 gap-x-4 gap-y-1.5">
          <Stat
            icon={<HardDrive className="size-3" />}
            label="recorded"
            value={s.completed_episodes}
            size="sm"
          />
          <Stat
            icon={<CheckCircle2 className="size-3 text-green-500" />}
            label="uploaded"
            value={s.uploads_completed}
            size="sm"
            className="text-green-600 dark:text-green-400"
          />
          <Stat
            icon={<Clock className="size-3" />}
            label="awaiting"
            value={s.awaiting_upload}
            size="sm"
          />
          {s.uploads_pending + s.uploads_uploading > 0 && (
            <Stat
              icon={<Upload className="size-3 text-blue-500" />}
              label="in progress"
              value={s.uploads_pending + s.uploads_uploading}
              size="sm"
            />
          )}
          {s.uploads_failed > 0 && (
            <Stat
              icon={<AlertTriangle className="size-3 text-destructive" />}
              label="failed"
              value={s.uploads_failed}
              size="sm"
              className="text-destructive font-medium"
            />
          )}
        </div>

        <div className="flex items-center gap-2">
          <div className="h-1.5 flex-1 rounded-full bg-muted overflow-hidden">
            <div
              className="h-full rounded-full bg-green-500 transition-all"
              style={{ width: `${uploadPct}%` }}
            />
          </div>
          <span className="text-xs text-muted-foreground tabular-nums w-10 text-right">
            {uploadPct}%
          </span>
        </div>
      </CardContent>
    </Card>
  );
}

// ---- Stat chip ----

function Stat({
  icon,
  label,
  value,
  className,
  size = "base",
}: {
  icon: React.ReactNode;
  label: string;
  value: number;
  className?: string;
  size?: "sm" | "base";
}) {
  return (
    <div
      className={`flex items-center gap-1.5 ${size === "sm" ? "text-xs" : "text-sm"}`}
    >
      {icon}
      <span className={className ?? "text-muted-foreground"}>
        <span className="font-medium tabular-nums">{value}</span> {label}
      </span>
    </div>
  );
}
