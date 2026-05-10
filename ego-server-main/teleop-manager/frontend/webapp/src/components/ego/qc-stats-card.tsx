import { AlertTriangle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { EgoEpisode } from "@/lib/types";

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}m ${s}s`;
}

function formatBytes(bytes: number): string {
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}

interface StatRow {
  label: string;
  value: string;
  flag?: boolean;
  flagLabel?: string;
}

function computeQcStats(episode: EgoEpisode): StatRow[] {
  const rows: StatRow[] = [];

  // Duration
  if (episode.duration_s != null) {
    rows.push({
      label: "Duration",
      value: formatDuration(episode.duration_s),
      flag: episode.duration_s < 5 || episode.duration_s > 7200,
      flagLabel: episode.duration_s < 5 ? "Very short" : episode.duration_s > 7200 ? "Very long" : undefined,
    });
  }

  // FPS + frame drops
  if (episode.fps && episode.duration_s && episode.frame_count) {
    const expected = episode.fps * episode.duration_s;
    const actualFps = episode.frame_count / episode.duration_s;
    const dropCount = Math.max(0, Math.round(expected - episode.frame_count));
    const dropPct = expected > 0 ? dropCount / expected : 0;

    rows.push({
      label: "FPS",
      value: `${actualFps.toFixed(1)} / ${episode.fps}`,
      flag: dropPct > 0.05,
      flagLabel: dropPct > 0.05 ? `${(dropPct * 100).toFixed(1)}% drops` : undefined,
    });

    rows.push({
      label: "Frame drops",
      value: `${dropCount.toLocaleString()} (${(dropPct * 100).toFixed(1)}%)`,
      flag: dropPct > 0.05,
    });
  } else if (episode.fps) {
    rows.push({ label: "FPS", value: String(episode.fps) });
  }

  // Bitrate
  if (episode.file_size_bytes && episode.duration_s && episode.duration_s > 0) {
    const mbPerMin = (episode.file_size_bytes / (1024 * 1024)) / (episode.duration_s / 60);
    rows.push({
      label: "Bitrate",
      value: `${mbPerMin.toFixed(0)} MB/min`,
      flag: mbPerMin < 50,
      flagLabel: mbPerMin < 50 ? "Suspiciously low" : undefined,
    });
  }

  // Resolution
  if (episode.resolution_w && episode.resolution_h) {
    rows.push({
      label: "Resolution",
      value: `${episode.resolution_w} × ${episode.resolution_h}`,
    });
  }

  // File size
  if (episode.file_size_bytes) {
    rows.push({
      label: "File size",
      value: formatBytes(episode.file_size_bytes),
    });
  }

  return rows;
}

export function QcStatsCard({ episode }: { episode: EgoEpisode }) {
  const rows = computeQcStats(episode);
  const hasFlags = rows.some((r) => r.flag);

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center gap-2">
          <CardTitle className="text-sm">Quality</CardTitle>
          {hasFlags && (
            <AlertTriangle className="size-3.5 text-amber-500" />
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-1.5">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">{row.label}</span>
            <div className="flex items-center gap-1.5">
              <span className={row.flag ? "text-amber-600 dark:text-amber-400 font-medium" : ""}>
                {row.value}
              </span>
              {row.flag && row.flagLabel && (
                <span className="text-[10px] text-amber-600 dark:text-amber-400 bg-amber-500/10 px-1.5 py-0.5 rounded">
                  {row.flagLabel}
                </span>
              )}
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
