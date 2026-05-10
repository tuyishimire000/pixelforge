// Dataset management page — list, filter, bulk ops, and manage all task datasets.

import { useState, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import type { RowSelectionState } from "@tanstack/react-table";
import { BarChart3, Check, CheckSquare, Database, Filter, Loader2, RefreshCw, Trash2, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";
import { DataTable } from "@/components/data-table/data-table";
import { createSelectColumn } from "@/components/data-table/select-column";
import { datasetColumns } from "@/components/datasets/dataset-columns";
import {
  useAllDatasets,
  useAggregateDataset,
  useBatchAggregate,
  useBatchDeleteDatasets,
  useUpdateTaskDataset,
  useDeleteDataset,
} from "@/lib/api/task-datasets";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogBody,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { formatBytes, formatDuration } from "@/lib/format";
import { QC_FILTER_OPTIONS, QC_FILTER_LABELS, type QcFilterValue } from "@/lib/qc-filter";
import type { TaskDatasetListItem } from "@/lib/types";

const STATUS_FILTERS = ["all", "no_dataset", "ready", "building", "queued", "failed"] as const;
type StatusFilter = (typeof STATUS_FILTERS)[number];

const STATUS_LABELS: Record<StatusFilter, string> = {
  all: "All",
  no_dataset: "No Dataset",
  ready: "Ready",
  building: "In Progress",
  queued: "Queued",
  failed: "Failed",
};

export function DatasetsPage() {
  const { data: datasets, isLoading } = useAllDatasets();
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [selected, setSelected] = useState<TaskDatasetListItem | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<TaskDatasetListItem | null>(null);
  const [batchMode, setBatchMode] = useState(false);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});
  const [qcFilter, setQcFilter] = useState<QcFilterValue>("approved_only");

  const aggregate = useAggregateDataset();
  const batchAggregate = useBatchAggregate();
  const batchDelete = useBatchDeleteDatasets();
  const updateDataset = useUpdateTaskDataset();
  const deleteDataset = useDeleteDataset();

  useBreadcrumb([{ label: "Datasets" }]);

  const filtered = useMemo(() => {
    if (!datasets) return [];
    if (statusFilter === "all") return datasets;
    if (statusFilter === "no_dataset") return datasets.filter((d) => d.status === null);
    if (statusFilter === "building") {
      return datasets.filter((d) => d.status === "building" || d.status === "syncing");
    }
    return datasets.filter((d) => d.status === statusFilter);
  }, [datasets, statusFilter]);

  const columns = useMemo(() => {
    if (!batchMode) return datasetColumns;
    return [createSelectColumn<TaskDatasetListItem>(), ...datasetColumns];
  }, [batchMode]);

  const selectedItems: TaskDatasetListItem[] = useMemo(() => {
    return Object.keys(rowSelection)
      .filter((k) => rowSelection[k])
      .map((k) => filtered[parseInt(k)])
      .filter((d): d is TaskDatasetListItem => d != null);
  }, [rowSelection, filtered]);

  const counts = useMemo(() => {
    if (!datasets) return {} as Record<StatusFilter, number>;
    return {
      all: datasets.length,
      no_dataset: datasets.filter((d) => d.status === null).length,
      ready: datasets.filter((d) => d.status === "ready").length,
      building: datasets.filter((d) => d.status === "building" || d.status === "syncing").length,
      queued: datasets.filter((d) => d.status === "queued").length,
      failed: datasets.filter((d) => d.status === "failed").length,
    };
  }, [datasets]);

  function handleRowClick(dataset: TaskDatasetListItem) {
    if (batchMode) return;
    setSelected(dataset);
  }

  function handleAggregate(ds: TaskDatasetListItem) {
    aggregate.mutate(
      { taskId: ds.task_id, qcFilter },
      {
        onSuccess: () => {
          setSyncQueued(true);
          toast.success(`Dataset sync queued for "${ds.task_name}"`);
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }

  function handleToggleShowcase(ds: TaskDatasetListItem) {
    if (!ds.id) return;
    updateDataset.mutate(
      { taskId: ds.task_id, datasetId: ds.id, is_showcase: !ds.is_showcase },
      {
        onSuccess: () =>
          toast.success(ds.is_showcase ? "Removed from showcase" : "Added to showcase"),
        onError: (err) => toast.error(err.message),
      },
    );
  }

  function handleDelete() {
    if (!deleteConfirm || !deleteConfirm.id) return;
    deleteDataset.mutate(
      { taskId: deleteConfirm.task_id, datasetId: deleteConfirm.id },
      {
        onSuccess: () => {
          toast.success("Dataset deleted");
          setDeleteConfirm(null);
          setSelected(null);
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }

  // -- Batch handlers --

  function exitBatchMode() {
    setBatchMode(false);
    setRowSelection({});
  }

  const aggregatable = selectedItems.filter(
    (d) => d.status === null || d.status === "ready" || d.status === "failed",
  );
  const deletable = selectedItems.filter(
    (d) => d.id != null && d.status !== "building" && d.status !== "syncing" && d.status !== "queued",
  );

  function handleBatchAggregate() {
    const taskIds = aggregatable.map((d) => d.task_id);
    batchAggregate.mutate({ taskIds, qcFilter }, {
      onSuccess: () => {
        toast.success(`Aggregation started for ${taskIds.length} tasks`);
        exitBatchMode();
      },
      onError: (err) => toast.error(err.message),
    });
  }

  function handleBatchDelete() {
    const items = deletable
      .filter((d) => d.id != null)
      .map((d) => ({ taskId: d.task_id, datasetId: d.id! }));
    batchDelete.mutate(items, {
      onSuccess: () => {
        toast.success(`Deleted ${items.length} datasets`);
        exitBatchMode();
      },
      onError: (err) => toast.error(err.message),
    });
  }

  const isBatchPending = batchAggregate.isPending || batchDelete.isPending;

  const [syncQueued, setSyncQueued] = useState(false);

  const hasDataset = selected?.id != null;
  const isBusy = selected?.status === "building" || selected?.status === "syncing" || selected?.status === "queued";

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-serif font-bold">Datasets</h1>
          <p className="text-muted-foreground mt-1">
            Manage aggregated training datasets across all tasks.
          </p>
        </div>
        <Button
          variant={batchMode ? "default" : "outline"}
          size="sm"
          onClick={() => (batchMode ? exitBatchMode() : setBatchMode(true))}
        >
          {batchMode ? <X className="size-3.5" /> : <CheckSquare className="size-3.5" />}
          {batchMode ? "Cancel" : "Bulk Actions"}
        </Button>
      </div>

      {/* Batch toolbar */}
      {batchMode && selectedItems.length > 0 && (
        <div className="flex items-center gap-3 rounded-lg border border-border bg-surface/50 px-4 py-2.5">
          <span className="text-sm text-muted-foreground">
            {selectedItems.length} selected
          </span>

          <div className="w-px h-5 bg-border" />

          <div className="flex items-center gap-1.5">
            <Filter className="size-3.5 text-muted-foreground" />
            <Select value={qcFilter} onValueChange={(v) => setQcFilter(v as QcFilterValue)}>
              <SelectTrigger className="h-7 w-[160px] text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {QC_FILTER_OPTIONS.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {isBatchPending && (
            <span className="flex items-center gap-1.5 text-sm text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" />
              Processing...
            </span>
          )}

          <div className="ml-auto flex items-center gap-2">
            {deletable.length > 0 && (
              <Button
                variant="destructive"
                size="sm"
                onClick={handleBatchDelete}
                disabled={isBatchPending}
              >
                <Trash2 className="size-3.5" />
                Delete {deletable.length}
              </Button>
            )}
            {aggregatable.length > 0 && (
              <Button
                variant="highlight"
                size="sm"
                onClick={handleBatchAggregate}
                disabled={isBatchPending}
              >
                <Database className="size-3.5" />
                Aggregate {aggregatable.length}
              </Button>
            )}
          </div>
        </div>
      )}

      {/* Status filter pills */}
      <SegmentedControl
        value={statusFilter}
        onValueChange={(v) => {
          setStatusFilter(v as StatusFilter);
          setRowSelection({});
        }}
      >
        {STATUS_FILTERS.map((key) => (
          <SegmentedControlItem key={key} value={key}>
            {STATUS_LABELS[key]}
            {counts[key] != null && (
              <span className="ml-1.5 text-xs opacity-70">{counts[key]}</span>
            )}
          </SegmentedControlItem>
        ))}
      </SegmentedControl>

      {/* Table */}
      <DataTable
        columns={columns}
        data={filtered}
        isLoading={isLoading}
        onRowClick={handleRowClick}
        filterColumn="task_name"
        filterPlaceholder="Filter by task name..."
        enableRowSelection={batchMode}
        rowSelection={rowSelection}
        onRowSelectionChange={setRowSelection}
      />

      {/* Detail dialog */}
      <Dialog open={!!selected} onOpenChange={(open) => { if (!open) { setSelected(null); setSyncQueued(false); } }}>
        <DialogContent className="max-w-2xl">
          {selected && (
            <>
              <DialogHeader>
                <DialogTitle>{selected.task_name}</DialogTitle>
                {selected.s3_prefix && (
                  <DialogDescription>
                    <span className="font-mono text-xs">{selected.s3_prefix}</span>
                  </DialogDescription>
                )}
              </DialogHeader>

              <DialogBody>
                {!hasDataset ? (
                  <div className="space-y-5">
                    {syncQueued ? (
                      <div className="flex flex-col items-center gap-3 py-6">
                        <div className="rounded-xl bg-emerald-500/10 p-4">
                          <Check className="size-8 text-emerald-600" />
                        </div>
                        <div className="text-center">
                          <p className="text-sm font-medium">Aggregation queued</p>
                          <p className="text-sm text-muted-foreground mt-1 max-w-sm">
                            The dataset will be built in the background. This may take a few minutes depending on the number of episodes.
                          </p>
                        </div>
                      </div>
                    ) : (
                      <>
                        <div className="flex flex-col items-center gap-3 py-6">
                          <div className="rounded-xl bg-muted p-4">
                            <Database className="size-8 text-muted-foreground" />
                          </div>
                          <p className="text-sm text-muted-foreground text-center max-w-sm">
                            Aggregate completed episodes from this task's
                            collections into a single LeRobot dataset.
                          </p>
                        </div>
                        <QcFilterInline value={qcFilter} onChange={setQcFilter} />
                        <div className="flex justify-end">
                          <Button
                            size="sm"
                            onClick={() => handleAggregate(selected)}
                            disabled={aggregate.isPending}
                          >
                            {aggregate.isPending ? (
                              <Loader2 className="size-3.5 animate-spin" />
                            ) : (
                              <Database className="size-3.5" />
                            )}
                            Aggregate Dataset
                          </Button>
                        </div>
                      </>
                    )}
                  </div>
                ) : (
                  <div className="space-y-5">
                    {/* Status row */}
                    <div className="flex items-center gap-2">
                      <Badge
                        variant="chip"
                        className={
                          selected.status === "ready"
                            ? "bg-emerald-500/10 text-emerald-600 border-emerald-500/20"
                            : selected.status === "failed"
                              ? "bg-destructive/10 text-destructive border-destructive/20"
                              : ""
                        }
                      >
                        {selected.status ?? "—"}
                      </Badge>
                      {selected.version > 0 && (
                        <span className="text-xs text-muted-foreground">v{selected.version}</span>
                      )}
                      {selected.qc_filter_used && (
                        <Badge variant="chip" className="text-xs ml-auto">
                          {QC_FILTER_LABELS[selected.qc_filter_used] ?? selected.qc_filter_used}
                        </Badge>
                      )}
                    </div>

                    {/* Stats grid */}
                    <div className="grid grid-cols-4 gap-3">
                      <StatItem label="Episodes" value={selected.total_episodes > 0 ? selected.total_episodes.toLocaleString() : "—"} />
                      <StatItem label="Frames" value={selected.total_frames > 0 ? selected.total_frames.toLocaleString() : "—"} />
                      <StatItem label="Duration" value={formatDuration(selected.total_duration_secs)} />
                      <StatItem label="Size" value={selected.total_bytes != null ? formatBytes(selected.total_bytes) : "—"} />
                    </div>

                    {selected.error_message && (
                      <div className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
                        {selected.error_message}
                      </div>
                    )}

                    {selected.skipped_episodes > 0 && (
                      <p className="text-xs text-amber-500">
                        {selected.skipped_episodes} episodes skipped during aggregation
                      </p>
                    )}

                    {/* Re-sync section */}
                    <div className="rounded-lg border border-border p-4 space-y-3">
                      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Re-sync</p>
                      {syncQueued ? (
                        <div className="flex items-center gap-2 rounded-lg bg-emerald-500/10 border border-emerald-500/20 px-3 py-2.5">
                          <Check className="size-4 text-emerald-600 shrink-0" />
                          <div>
                            <p className="text-sm font-medium text-emerald-600">Sync queued</p>
                            <p className="text-xs text-muted-foreground">
                              The dataset will rebuild in the background. This may take a few minutes.
                            </p>
                          </div>
                        </div>
                      ) : (
                        <>
                          <QcFilterInline value={qcFilter} onChange={setQcFilter} />
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => handleAggregate(selected)}
                            disabled={aggregate.isPending || isBusy}
                          >
                            {aggregate.isPending ? (
                              <Loader2 className="size-3.5 animate-spin" />
                            ) : (
                              <RefreshCw className="size-3.5" />
                            )}
                            Re-sync Dataset
                          </Button>
                        </>
                      )}
                    </div>
                  </div>
                )}
              </DialogBody>

              {hasDataset && (
                <DialogFooter className="border-t border-border pt-4">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="mr-auto text-destructive hover:text-destructive"
                    onClick={() => setDeleteConfirm(selected)}
                    disabled={isBusy}
                  >
                    <Trash2 className="size-3.5" />
                    Delete
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => handleToggleShowcase(selected)}
                    disabled={updateDataset.isPending}
                  >
                    {selected.is_showcase ? "Remove from Showcase" : "Showcase"}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => navigate(`/tasks/${selected.task_id}`)}
                  >
                    Open Task
                  </Button>
                  {selected.status === "ready" && (
                    <Button
                      size="sm"
                      onClick={() => navigate(`/tasks/${selected.task_id}?tab=data`)}
                    >
                      <BarChart3 className="size-3.5" />
                      Explore Data
                    </Button>
                  )}
                </DialogFooter>
              )}
            </>
          )}
        </DialogContent>
      </Dialog>

      {/* Delete confirmation */}
      <Dialog open={!!deleteConfirm} onOpenChange={(open) => !open && setDeleteConfirm(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete dataset?</DialogTitle>
            <DialogDescription>
              This will remove the dataset record for "{deleteConfirm?.task_name}".
              The S3 files will not be deleted.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setDeleteConfirm(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              size="sm"
              onClick={handleDelete}
              disabled={deleteDataset.isPending}
            >
              {deleteDataset.isPending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Trash2 className="size-3.5" />
              )}
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Shared components
// ---------------------------------------------------------------------------

function QcFilterInline({
  value,
  onChange,
}: {
  value: QcFilterValue;
  onChange: (v: QcFilterValue) => void;
}) {
  return (
    <div className="flex items-center gap-3">
      <div className="flex items-center gap-1.5 shrink-0">
        <Filter className="size-3.5 text-muted-foreground" />
        <span className="text-xs text-muted-foreground">Episode filter:</span>
      </div>
      <Select value={value} onValueChange={(v) => onChange(v as QcFilterValue)}>
        <SelectTrigger className="h-8 w-[200px] text-xs">
          <SelectValue>
            {QC_FILTER_LABELS[value] ?? value}
          </SelectValue>
        </SelectTrigger>
        <SelectContent>
          {QC_FILTER_OPTIONS.map((opt) => (
            <SelectItem key={opt.value} value={opt.value}>
              <span>{opt.label}</span>
              <span className="text-xs text-muted-foreground ml-2">{opt.description}</span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

function StatItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border px-4 py-3">
      <p className="text-[11px] text-muted-foreground uppercase tracking-wide">{label}</p>
      <p className="text-lg font-serif font-bold tabular-nums mt-0.5">{value}</p>
    </div>
  );
}
