// Dataset aggregation dialog — opened from the task header button.
// Shows full dataset status, stats, sync controls, and QC filter configuration.

import { useState } from "react";
import { toast } from "sonner";
import {
  CheckCircle2,
  Database,
  Filter,
  Loader2,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogBody,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useTaskDataset, useAggregateDataset, useUpdateTaskDataset } from "@/lib/api/task-datasets";
import { formatBytes, formatDuration } from "@/lib/format";
import { QC_FILTER_OPTIONS, QC_FILTER_LABELS, type QcFilterValue } from "@/lib/qc-filter";

// ---------------------------------------------------------------------------
// Header button — shows compact dataset status, opens dialog on click
// ---------------------------------------------------------------------------

export function DatasetHeaderButton({ taskId }: { taskId: string }) {
  const [open, setOpen] = useState(false);
  const { data: dataset, isLoading } = useTaskDataset(taskId);
  const aggregate = useAggregateDataset();

  if (isLoading) return null;

  const isBusy = dataset?.status === "building" || dataset?.status === "syncing" || dataset?.status === "queued";

  const handleQuickSync = (e: React.MouseEvent) => {
    if (!dataset) {
      e.stopPropagation();
      aggregate.mutate(
        { taskId },
        {
          onSuccess: () => {
            toast.success("Dataset sync started");
            setOpen(true);
          },
          onError: (err) => toast.error(err.message),
        },
      );
      return;
    }
    setOpen(true);
  };

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={handleQuickSync}
        disabled={aggregate.isPending}
      >
        {aggregate.isPending || isBusy ? (
          <Loader2 className="size-3.5 animate-spin" />
        ) : dataset?.status === "ready" ? (
          <CheckCircle2 className="size-3.5 text-emerald-500" />
        ) : dataset?.status === "failed" ? (
          <XCircle className="size-3.5 text-destructive" />
        ) : (
          <Database className="size-3.5" />
        )}
        {!dataset
          ? "Aggregate Dataset"
          : isBusy
            ? "Syncing..."
            : dataset.status === "ready"
              ? `Dataset v${dataset.version}`
              : dataset.status === "failed"
                ? "Dataset Failed"
                : "Dataset"}
      </Button>

      <DatasetDialog taskId={taskId} open={open} onOpenChange={setOpen} />
    </>
  );
}

// ---------------------------------------------------------------------------
// Dialog — full dataset details and controls
// ---------------------------------------------------------------------------

function DatasetDialog({
  taskId,
  open,
  onOpenChange,
}: {
  taskId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { data: dataset, isLoading } = useTaskDataset(taskId);
  const aggregate = useAggregateDataset();
  const updateDataset = useUpdateTaskDataset();
  const [qcFilter, setQcFilter] = useState<QcFilterValue>("approved_only");

  const handleSync = (filter?: QcFilterValue) => {
    aggregate.mutate(
      { taskId, qcFilter: filter ?? qcFilter },
      {
        onSuccess: () => toast.success("Dataset sync started"),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  const isBusy = dataset?.status === "building" || dataset?.status === "syncing" || dataset?.status === "queued";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Aggregated Dataset</DialogTitle>
          <DialogDescription>
            Merge collections into a single training dataset
          </DialogDescription>
        </DialogHeader>

        <DialogBody>
          {isLoading ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="size-5 animate-spin text-muted-foreground" />
            </div>
          ) : !dataset ? (
            <EmptyState
              qcFilter={qcFilter}
              onQcFilterChange={setQcFilter}
              onSync={() => handleSync()}
              isPending={aggregate.isPending}
            />
          ) : isBusy ? (
            <BuildingState dataset={dataset} />
          ) : dataset.status === "failed" ? (
            <FailedState
              dataset={dataset}
              qcFilter={qcFilter}
              onQcFilterChange={setQcFilter}
              onRetry={() => handleSync()}
              isPending={aggregate.isPending}
            />
          ) : (
            <ReadyState
              dataset={dataset}
              taskId={taskId}
              qcFilter={qcFilter}
              onQcFilterChange={setQcFilter}
              onSync={() => handleSync()}
              syncPending={aggregate.isPending}
              updateDataset={updateDataset}
            />
          )}
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// QC Filter selector
// ---------------------------------------------------------------------------

function QcFilterSelect({
  value,
  onChange,
}: {
  value: QcFilterValue;
  onChange: (value: QcFilterValue) => void;
}) {
  return (
    <div className="space-y-1.5">
      <label className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
        <Filter className="size-3" />
        Episode Filter
      </label>
      <Select value={value} onValueChange={(v) => onChange(v as QcFilterValue)}>
        <SelectTrigger className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {QC_FILTER_OPTIONS.map((opt) => (
            <SelectItem key={opt.value} value={opt.value}>
              <div className="flex flex-col">
                <span>{opt.label}</span>
                <span className="text-xs text-muted-foreground">{opt.description}</span>
              </div>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sub-states
// ---------------------------------------------------------------------------

function EmptyState({
  qcFilter,
  onQcFilterChange,
  onSync,
  isPending,
}: {
  qcFilter: QcFilterValue;
  onQcFilterChange: (v: QcFilterValue) => void;
  onSync: () => void;
  isPending: boolean;
}) {
  return (
    <div className="space-y-5">
      <div className="flex flex-col items-center gap-3 py-4">
        <div className="rounded-xl bg-muted p-4">
          <Database className="size-8 text-muted-foreground" />
        </div>
        <p className="text-sm text-muted-foreground text-center max-w-xs">
          No dataset has been created yet. Aggregate completed episodes from
          this task's collections into a single LeRobot dataset.
        </p>
      </div>

      <QcFilterSelect value={qcFilter} onChange={onQcFilterChange} />

      <Button className="w-full" onClick={onSync} disabled={isPending}>
        {isPending ? (
          <Loader2 className="size-4 animate-spin" />
        ) : (
          <Database className="size-4" />
        )}
        Aggregate Dataset
      </Button>
    </div>
  );
}

function BuildingState({ dataset }: { dataset: { status: string; source_collection_ids: string[]; qc_filter_used: string | null } }) {
  return (
    <div className="flex flex-col items-center gap-4 py-6">
      <div className="rounded-xl bg-muted p-4">
        <Loader2 className="size-8 text-muted-foreground animate-spin" />
      </div>
      <div className="text-center space-y-2">
        <p className="text-sm font-medium">
          {dataset.status === "syncing"
            ? "Syncing dataset..."
            : dataset.status === "queued"
              ? "Queued for processing..."
              : "Building dataset..."}
        </p>
        <p className="text-xs text-muted-foreground">
          {dataset.status === "syncing"
            ? "Updating with new episodes"
            : dataset.status === "queued"
              ? "Waiting for worker to start sync"
              : `Merging episodes from ${dataset.source_collection_ids.length} collections`}
        </p>
        {dataset.qc_filter_used && (
          <Badge variant="chip" className="text-xs">
            {QC_FILTER_LABELS[dataset.qc_filter_used] ?? dataset.qc_filter_used}
          </Badge>
        )}
      </div>
    </div>
  );
}

function FailedState({
  dataset,
  qcFilter,
  onQcFilterChange,
  onRetry,
  isPending,
}: {
  dataset: { error_message: string | null; qc_filter_used: string | null };
  qcFilter: QcFilterValue;
  onQcFilterChange: (v: QcFilterValue) => void;
  onRetry: () => void;
  isPending: boolean;
}) {
  return (
    <div className="space-y-5">
      <div className="flex flex-col items-center gap-3 py-4">
        <div className="rounded-xl bg-destructive/10 p-4">
          <XCircle className="size-8 text-destructive" />
        </div>
        <div className="text-center space-y-1">
          <p className="text-sm font-medium">Dataset sync failed</p>
          {dataset.error_message && (
            <p className="text-xs text-muted-foreground max-w-sm">
              {dataset.error_message}
            </p>
          )}
          {dataset.qc_filter_used && (
            <p className="text-xs text-muted-foreground">
              Filter used: {QC_FILTER_LABELS[dataset.qc_filter_used] ?? dataset.qc_filter_used}
            </p>
          )}
        </div>
      </div>

      <QcFilterSelect value={qcFilter} onChange={onQcFilterChange} />

      <Button variant="outline" className="w-full" onClick={onRetry} disabled={isPending}>
        {isPending ? (
          <Loader2 className="size-4 animate-spin" />
        ) : (
          <RefreshCw className="size-4" />
        )}
        Retry
      </Button>
    </div>
  );
}

function ReadyState({
  dataset,
  taskId,
  qcFilter,
  onQcFilterChange,
  onSync,
  syncPending,
  updateDataset,
}: {
  dataset: {
    id: string;
    version: number;
    total_episodes: number;
    total_frames: number;
    total_duration_secs: number;
    total_bytes: number | null;
    s3_prefix: string | null;
    last_synced_at: string | null;
    skipped_episodes: number;
    is_showcase: boolean;
    qc_filter_used: string | null;
  };
  taskId: string;
  qcFilter: QcFilterValue;
  onQcFilterChange: (v: QcFilterValue) => void;
  onSync: () => void;
  syncPending: boolean;
  updateDataset: ReturnType<typeof useUpdateTaskDataset>;
}) {
  return (
    <div className="space-y-5">
      {/* Status row */}
      <div className="flex items-center gap-3">
        <div className="rounded-lg bg-emerald-500/10 p-2.5">
          <CheckCircle2 className="size-5 text-emerald-500" />
        </div>
        <div className="flex-1">
          <p className="text-sm font-medium">
            Dataset Ready
            <span className="ml-1.5 text-xs font-normal text-muted-foreground">
              v{dataset.version}
            </span>
          </p>
          {dataset.last_synced_at && (
            <p className="text-xs text-muted-foreground">
              Last synced {new Date(dataset.last_synced_at).toLocaleString()}
            </p>
          )}
        </div>
        {dataset.qc_filter_used && (
          <Badge variant="chip" className="text-xs shrink-0">
            {QC_FILTER_LABELS[dataset.qc_filter_used] ?? dataset.qc_filter_used}
          </Badge>
        )}
      </div>

      {/* Stats grid */}
      <div className="grid grid-cols-2 gap-3">
        <StatItem label="Episodes" value={String(dataset.total_episodes)} />
        <StatItem label="Frames" value={dataset.total_frames.toLocaleString()} />
        <StatItem label="Duration" value={formatDuration(dataset.total_duration_secs)} />
        <StatItem
          label="Size"
          value={dataset.total_bytes != null ? formatBytes(dataset.total_bytes) : "-"}
        />
      </div>

      {dataset.skipped_episodes > 0 && (
        <p className="text-xs text-amber-500">
          {dataset.skipped_episodes} episodes skipped during sync
        </p>
      )}

      {/* S3 path */}
      {dataset.s3_prefix && (
        <div className="rounded-lg bg-muted px-3 py-2">
          <p className="text-xs text-muted-foreground font-mono truncate">
            {dataset.s3_prefix}
          </p>
        </div>
      )}

      {/* Re-sync config */}
      <QcFilterSelect value={qcFilter} onChange={onQcFilterChange} />

      {/* Actions */}
      <div className="flex items-center justify-between pt-1">
        <label className="flex items-center gap-2 cursor-pointer">
          <Checkbox
            checked={dataset.is_showcase}
            onCheckedChange={(checked) => {
              updateDataset.mutate(
                {
                  taskId,
                  datasetId: dataset.id,
                  is_showcase: !!checked,
                },
                {
                  onSuccess: () =>
                    toast.success(
                      checked
                        ? "Dataset added to showcase"
                        : "Dataset removed from showcase",
                    ),
                  onError: (err) => toast.error(err.message),
                },
              );
            }}
            disabled={updateDataset.isPending}
          />
          <span className="text-sm text-muted-foreground">Showcase</span>
        </label>
        <Button variant="outline" size="sm" onClick={onSync} disabled={syncPending}>
          {syncPending ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <RefreshCw className="size-4" />
          )}
          Re-sync
        </Button>
      </div>
    </div>
  );
}

function StatItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border px-3 py-2">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-lg font-semibold tabular-nums">{value}</p>
    </div>
  );
}
