// Advanced analytics section: autocorrelation, variance, PCA.
// Lazy-loaded — only fetches data when the dataset is ready.

import { Loader2, Sparkles } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { useDatasetInsights } from "@/lib/api/dataset-analytics";
import { AutocorrelationChart } from "./autocorrelation-chart";
import { VarianceHeatmap } from "./variance-heatmap";
import { StateScatter } from "./state-scatter";

interface InsightsSectionProps {
  datasetId: string | null;
}

export function InsightsSection({ datasetId }: InsightsSectionProps) {
  const { data: insights, isLoading } = useDatasetInsights(datasetId);

  if (!datasetId) return null;

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-6 w-48" />
        <Skeleton className="h-[200px] w-full" />
      </div>
    );
  }

  // Not yet computed
  if (!insights || insights.status === "not_computed") {
    return (
      <div className="flex flex-col items-center gap-3 py-8">
        <div className="rounded-xl bg-muted p-4">
          <Sparkles className="size-8 text-muted-foreground" />
        </div>
        <p className="text-sm text-muted-foreground text-center max-w-sm">
          Insights are computed during dataset aggregation.
          Re-aggregate the dataset to generate autocorrelation, variance, and PCA analytics.
        </p>
      </div>
    );
  }

  // Failed
  if (insights.status === "failed") {
    return (
      <div className="flex flex-col items-center gap-3 py-8">
        <p className="text-sm text-destructive">
          Insight computation failed: {insights.error_message ?? "Unknown error"}
        </p>
        <p className="text-xs text-muted-foreground">
          Re-aggregate the dataset to retry.
        </p>
      </div>
    );
  }

  // Ready — render charts
  const hasAutocorrelation =
    (insights.action_autocorrelation && insights.action_autocorrelation.length > 0) ||
    (insights.state_autocorrelation && insights.state_autocorrelation.length > 0);
  const hasVariance =
    (insights.action_variance && insights.action_variance.length > 0) ||
    (insights.state_variance && insights.state_variance.length > 0);
  const hasPca = insights.pca_start_states && insights.pca_start_states.length > 0;

  if (!hasAutocorrelation && !hasVariance && !hasPca) {
    return (
      <p className="text-sm text-muted-foreground py-4 text-center">
        Insights computed but no data available for visualization.
      </p>
    );
  }

  return (
    <div className="space-y-6">
      {/* Autocorrelation — side by side */}
      {hasAutocorrelation && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {insights.action_autocorrelation &&
            insights.action_autocorrelation.length > 0 && (
              <AutocorrelationChart
                title="Action Autocorrelation"
                data={insights.action_autocorrelation}
              />
            )}
          {insights.state_autocorrelation &&
            insights.state_autocorrelation.length > 0 && (
              <AutocorrelationChart
                title="State Autocorrelation"
                data={insights.state_autocorrelation}
              />
            )}
        </div>
      )}

      {/* Variance — side by side */}
      {hasVariance && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {insights.action_variance && insights.action_variance.length > 0 && (
            <VarianceHeatmap
              title="Action Variance"
              data={insights.action_variance}
            />
          )}
          {insights.state_variance && insights.state_variance.length > 0 && (
            <VarianceHeatmap
              title="State Variance"
              data={insights.state_variance}
            />
          )}
        </div>
      )}

      {/* PCA Scatter */}
      {hasPca && (
        <StateScatter
          points={insights.pca_start_states!}
          explainedVariance={insights.pca_explained_variance ?? []}
        />
      )}
    </div>
  );
}
