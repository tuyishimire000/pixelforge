// Grid of metric histograms for quality distributions.

import { MetricHistogram } from "./metric-histogram";
import { METRIC_CONFIG, type MetricKey } from "@/lib/chart-utils";
import type { DatasetOverviewResponse, MetricDistribution } from "@/lib/api/dataset-analytics";

interface QualityDistributionsProps {
  data: DatasetOverviewResponse;
}

const DISTRIBUTION_FIELDS: Array<{
  key: keyof DatasetOverviewResponse;
  metricKey: MetricKey;
}> = [
  { key: "mean_jerk", metricKey: "mean_jerk" },
  { key: "mean_action_norm", metricKey: "mean_action_norm" },
  { key: "alignment_score", metricKey: "alignment_score" },
];

export function QualityDistributions({ data }: QualityDistributionsProps) {
  const available = DISTRIBUTION_FIELDS.filter((f) => {
    const dist = data[f.key] as MetricDistribution | null;
    return dist && dist.stats.mean != null && dist.histogram.length > 0;
  });

  const hasDuration = data.duration && data.duration.stats.mean != null;

  if (!hasDuration && available.length === 0) {
    return (
      <p className="text-sm text-muted-foreground py-6 text-center">
        No quality metric distributions available. Run QC checks on episodes first.
      </p>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {hasDuration && (
        <MetricHistogram
          title="Duration"
          histogram={data.duration!.histogram}
          mean={data.duration!.stats.mean!}
          p5={data.duration!.stats.p5 ?? data.duration!.stats.min ?? 0}
          p95={data.duration!.stats.p95 ?? data.duration!.stats.max ?? 0}
          unit="s"
        />
      )}
      {available.map(({ key, metricKey }) => {
        const dist = data[key] as MetricDistribution;
        const config = METRIC_CONFIG[metricKey];
        return (
          <MetricHistogram
            key={key}
            title={config.label}
            histogram={dist.histogram}
            mean={dist.stats.mean!}
            p5={dist.stats.p5 ?? dist.stats.min ?? 0}
            p95={dist.stats.p95 ?? dist.stats.max ?? 0}
            unit={config.unit || undefined}
          />
        );
      })}
    </div>
  );
}
