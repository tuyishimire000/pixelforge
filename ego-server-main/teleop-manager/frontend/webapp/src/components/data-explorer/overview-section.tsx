// Overview section: stat cards.

import { Hash, Timer, Clock, type LucideIcon } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDuration } from "@/lib/format";
import { QC_STATUS_COLORS } from "@/lib/chart-utils";
import type { DatasetOverviewResponse } from "@/lib/api/dataset-analytics";

interface OverviewSectionProps {
  data: DatasetOverviewResponse;
}

function StatCard({
  icon: Icon,
  label,
  value,
  subtext,
}: {
  icon: LucideIcon;
  label: string;
  value: string | number;
  subtext: string;
}) {
  return (
    <Card>
      <CardContent className="pt-0">
        <div className="flex items-center gap-3">
          <div className="rounded-lg bg-muted p-2.5">
            <Icon className="h-5 w-5 text-muted-foreground" />
          </div>
          <div className="space-y-0.5">
            <p className="text-sm text-muted-foreground">{label}</p>
            <p className="text-3xl font-serif font-bold tracking-tight">
              {value}
            </p>
            <p className="text-xs text-muted-foreground">{subtext}</p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export function OverviewSectionSkeleton() {
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
      {Array.from({ length: 3 }).map((_, i) => (
        <Skeleton key={i} className="h-24" />
      ))}
    </div>
  );
}

function QcStatusBar({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (total === 0) return null;

  const entries = Object.entries(counts).filter(([, count]) => count > 0);

  return (
    <div className="space-y-1.5 mt-2">
      <div className="flex h-2 rounded-full overflow-hidden">
        {entries.map(([status, count]) => (
          <div
            key={status}
            className="h-full"
            style={{
              width: `${(count / total) * 100}%`,
              backgroundColor: QC_STATUS_COLORS[status] ?? "#8e8e93",
            }}
          />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-2.5 gap-y-0.5">
        {entries.map(([status, count]) => (
          <div key={status} className="flex items-center gap-1 text-[10px]">
            <span
              className="inline-block size-1.5 rounded-full shrink-0"
              style={{ backgroundColor: QC_STATUS_COLORS[status] ?? "#8e8e93" }}
            />
            <span className="text-muted-foreground capitalize">
              {status.replace("_", " ")}
            </span>
            <span className="font-mono tabular-nums text-foreground">
              {count}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function OverviewSection({ data }: OverviewSectionProps) {
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
      <Card>
        <CardContent className="pt-0">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-muted p-2.5">
              <Hash className="h-5 w-5 text-muted-foreground" />
            </div>
            <div className="space-y-0.5">
              <p className="text-sm text-muted-foreground">Episodes</p>
              <p className="text-3xl font-serif font-bold tracking-tight">
                {data.episode_count.toLocaleString()}
              </p>
              <p className="text-xs text-muted-foreground">
                {data.episodes_with_qc} with QC
              </p>
            </div>
          </div>
          <QcStatusBar counts={data.qc_status_counts} />
        </CardContent>
      </Card>
      <StatCard
        icon={Timer}
        label="Total Duration"
        value={
          data.duration?.stats.mean != null
            ? formatDuration(data.duration.stats.mean * data.episode_count)
            : "--"
        }
        subtext={
          data.duration?.stats.mean != null
            ? `avg ${data.duration.stats.mean.toFixed(1)}s per episode`
            : "no data"
        }
      />
      <StatCard
        icon={Clock}
        label="Avg Sample Rate"
        value={
          data.hz_variance?.stats.mean != null
            ? data.hz_variance.stats.mean.toFixed(1)
            : "--"
        }
        subtext="Hz"
      />
    </div>
  );
}
