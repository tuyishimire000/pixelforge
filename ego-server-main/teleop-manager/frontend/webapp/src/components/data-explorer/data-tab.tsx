// Root Data Explorer tab — fetches dataset analytics and renders all sections.

import { Database, Loader2 } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { useTaskDataset } from "@/lib/api/task-datasets";
import { useDatasetOverview, useDatasetEpisodes } from "@/lib/api/dataset-analytics";
import { OverviewSection, OverviewSectionSkeleton } from "./overview-section";
import { QualityDistributions } from "./quality-distributions";
import { EpisodeExplorer } from "./episode-explorer";

import { InsightsSection } from "./insights-section";

interface DataTabProps {
  taskId: string;
}

export function DataTab({ taskId }: DataTabProps) {
  const { data: dataset, isLoading: datasetLoading } = useTaskDataset(taskId);

  const datasetId = dataset?.status === "ready" ? dataset.id : null;

  const { data: overview, isLoading: overviewLoading } =
    useDatasetOverview(datasetId);
  const { data: episodesData, isLoading: episodesLoading } =
    useDatasetEpisodes(datasetId);

  // Loading dataset info
  if (datasetLoading) {
    return (
      <div className="space-y-6">
        <OverviewSectionSkeleton />
      </div>
    );
  }

  // No dataset yet
  if (!dataset) {
    return (
      <div className="flex flex-col items-center justify-center py-16 gap-3">
        <div className="rounded-xl bg-muted p-4">
          <Database className="size-8 text-muted-foreground" />
        </div>
        <p className="text-sm text-muted-foreground text-center max-w-sm">
          No dataset has been aggregated for this task yet.
          Aggregate a dataset from the Datasets page to view analytics.
        </p>
      </div>
    );
  }

  // Dataset is building/syncing
  if (dataset.status === "building" || dataset.status === "syncing" || dataset.status === "queued") {
    return (
      <div className="flex flex-col items-center justify-center py-16 gap-3">
        <Loader2 className="size-8 animate-spin text-muted-foreground" />
        <p className="text-sm text-muted-foreground">
          Dataset is {dataset.status}... Analytics will be available once complete.
        </p>
      </div>
    );
  }

  // Dataset failed
  if (dataset.status === "failed") {
    return (
      <div className="flex flex-col items-center justify-center py-16 gap-3">
        <div className="rounded-xl bg-destructive/10 p-4">
          <Database className="size-8 text-destructive" />
        </div>
        <p className="text-sm text-destructive text-center max-w-sm">
          Dataset aggregation failed: {dataset.error_message ?? "Unknown error"}
        </p>
      </div>
    );
  }

  // Dataset ready — show analytics
  return (
    <div className="space-y-8">
      {/* Overview */}
      <section>
        <h2 className="text-lg font-serif font-semibold mb-4">Overview</h2>
        {overviewLoading || !overview ? (
          <OverviewSectionSkeleton />
        ) : (
          <OverviewSection data={overview} />
        )}
      </section>

      {/* Distributions */}
      {overview && (
        <section>
          <h2 className="text-lg font-serif font-semibold mb-4">
            Distributions
          </h2>
          <QualityDistributions data={overview} />
        </section>
      )}

      {/* Episode Explorer */}
      <section>
        <h2 className="text-lg font-serif font-semibold mb-4">
          Episode Explorer
        </h2>
        <EpisodeExplorer
          episodes={episodesData?.episodes ?? []}
          isLoading={episodesLoading}
        />
      </section>

      {/* Advanced Insights */}
      <section>
        <h2 className="text-lg font-serif font-semibold mb-4">
          Advanced Insights
        </h2>
        <InsightsSection datasetId={datasetId} />
      </section>
    </div>
  );
}
