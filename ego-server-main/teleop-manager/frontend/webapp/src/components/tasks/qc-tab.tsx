// QC tab for task detail: summary bar, reviewer pool, results table, dedicated review page.

import { useState, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  type RowSelectionState,
  type SortingState,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  getPaginationRowModel,
  useReactTable,
} from "@tanstack/react-table";
import {
  CheckCircle2,
  Eye,
  Flag,
  Send,
  ShieldCheck,
  UserPlus,
  X,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { DataTablePagination } from "@/components/data-table/data-table-pagination";
import { getQcColumns } from "@/components/qc/qc-columns";
import { QcBatchToolbar } from "@/components/qc/qc-batch-toolbar";
import { useQcQueue, type CameraVideo } from "@/lib/api/qc";
import {
  useTaskQcReviewers,
  useSetTaskQcReviewers,
  useDistributeQcReviews,
  type QcReviewer,
} from "@/lib/api/task-qc";
import { useUsers } from "@/lib/api/users";
import { cn } from "@/lib/utils";
import type { QcResult } from "@/lib/types";

// ---- Status styling ----

const STATUS_CONFIG: Record<string, { icon: typeof Eye; label: string; className: string }> = {
  needs_review: { icon: Eye, label: "Needs Review", className: "bg-blue-500/10 text-blue-600 dark:text-blue-400" },
  flagged: { icon: Flag, label: "Flagged", className: "bg-orange-500/10 text-orange-600 dark:text-orange-400" },
  approved: { icon: CheckCircle2, label: "Approved", className: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  rejected: { icon: XCircle, label: "Rejected", className: "bg-red-500/10 text-red-600 dark:text-red-400" },
};

// ---- Summary Bar ----

function QcSummaryBar({ results }: { results: QcResult[] }) {
  const counts = useMemo(() => {
    const c = { needs_review: 0, flagged: 0, approved: 0, rejected: 0 };
    for (const r of results) {
      if (r.status in c) c[r.status as keyof typeof c]++;
    }
    return c;
  }, [results]);

  const humanReviewed = counts.approved + counts.rejected;
  const passRate = humanReviewed > 0 ? ((counts.approved / humanReviewed) * 100).toFixed(1) : null;

  return (
    <div className="flex items-center gap-4 flex-wrap">
      {Object.entries(STATUS_CONFIG).map(([status, cfg]) => {
        const Icon = cfg.icon;
        const count = counts[status as keyof typeof counts] ?? 0;
        return (
          <div key={status} className={cn("flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[12px] font-medium", cfg.className)}>
            <Icon className="size-3.5" />
            {count} {cfg.label.toLowerCase()}
          </div>
        );
      })}
      {passRate !== null && (
        <div className="text-[12px] text-muted-foreground ml-auto">
          Pass rate: <span className="font-semibold text-foreground">{passRate}%</span>
          <span className="text-[11px] ml-1">({humanReviewed} reviewed)</span>
        </div>
      )}
    </div>
  );
}

// ---- Reviewer Pool ----

function ReviewerPool({
  taskId,
  reviewers,
  isLoading,
}: {
  taskId: string;
  reviewers: QcReviewer[];
  isLoading: boolean;
}) {
  const [addOpen, setAddOpen] = useState(false);
  const [selectedUserId, setSelectedUserId] = useState("");
  const { data: users } = useUsers();
  const setReviewers = useSetTaskQcReviewers(taskId);

  const reviewerIds = useMemo(() => new Set(reviewers.map((r) => r.id)), [reviewers]);

  const availableUsers = useMemo(
    () => (users ?? []).filter((u) => !reviewerIds.has(u.id) && u.role !== "admin"),
    [users, reviewerIds],
  );

  function handleAdd() {
    if (!selectedUserId) return;
    const newIds = [...Array.from(reviewerIds), selectedUserId];
    setReviewers.mutate(newIds, {
      onSuccess: () => { toast.success("Reviewer added"); setAddOpen(false); setSelectedUserId(""); },
      onError: (e) => toast.error(`Failed: ${e.message}`),
    });
  }

  function handleRemove(id: string) {
    const newIds = Array.from(reviewerIds).filter((rid) => rid !== id);
    setReviewers.mutate(newIds, {
      onSuccess: () => toast.success("Reviewer removed"),
      onError: (e) => toast.error(`Failed: ${e.message}`),
    });
  }

  if (isLoading) return <Skeleton className="h-20" />;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="text-sm font-semibold">QC Reviewers</CardTitle>
          <Button variant="outline" size="sm" onClick={() => setAddOpen(true)}>
            <UserPlus className="size-3.5 mr-1.5" />
            Add
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {reviewers.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            No reviewers assigned. Add reviewers to distribute QC work.
          </p>
        ) : (
          <div className="space-y-2">
            {reviewers.map((r) => (
              <div key={r.id} className="flex items-center justify-between py-1.5">
                <div className="flex items-center gap-2">
                  <span className="text-[13px] font-medium">{r.display_name}</span>
                  <Badge variant="inline" className="text-[10px]">{r.role}</Badge>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[12px] text-muted-foreground">
                    {r.reviewed_count}/{r.total_assigned} reviewed
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="size-6 p-0 text-muted-foreground hover:text-destructive"
                    onClick={() => handleRemove(r.id)}
                  >
                    <X className="size-3.5" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>

      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>Add QC Reviewer</DialogTitle>
          </DialogHeader>
          <Select value={selectedUserId} onValueChange={setSelectedUserId}>
            <SelectTrigger>
              <SelectValue placeholder="Select user..." />
            </SelectTrigger>
            <SelectContent>
              {availableUsers.map((u) => (
                <SelectItem key={u.id} value={u.id}>
                  {u.display_name} ({u.role})
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAddOpen(false)}>Cancel</Button>
            <Button variant="highlight" onClick={handleAdd} disabled={!selectedUserId || setReviewers.isPending}>
              Add
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

// ---- Results Table ----

type QcFilter = "all" | "needs_review" | "flagged" | "approved" | "rejected";

function QcResultsTable({
  results,
  filter,
  onFilterChange,
  onReview,
}: {
  results: QcResult[];
  filter: QcFilter;
  onFilterChange: (f: QcFilter) => void;
  onReview: (qc: QcResult) => void;
}) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  const columns = useMemo(() => getQcColumns(true), []);

  const filtered = useMemo(() => {
    if (filter === "all") return results.filter((r) => r.status !== "pending" && r.status !== "discarded");
    return results.filter((r) => r.status === filter);
  }, [results, filter]);

  const table = useReactTable({
    data: filtered,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    onSortingChange: setSorting,
    onRowSelectionChange: setRowSelection,
    state: { sorting, rowSelection },
    initialState: {
      pagination: { pageSize: 20 },
    },
  });

  const selectedItems = table
    .getSelectedRowModel()
    .rows.map((row) => row.original);

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <Select value={filter} onValueChange={(v) => { onFilterChange(v as QcFilter); setRowSelection({}); }}>
          <SelectTrigger className="w-[160px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All</SelectItem>
            <SelectItem value="needs_review">Needs Review</SelectItem>
            <SelectItem value="flagged">Flagged</SelectItem>
            <SelectItem value="approved">Approved</SelectItem>
            <SelectItem value="rejected">Rejected</SelectItem>
          </SelectContent>
        </Select>
        <span className="text-[12px] text-muted-foreground">{filtered.length} results</span>
      </div>

      {selectedItems.length > 0 && (
        <QcBatchToolbar
          selectedItems={selectedItems}
          onComplete={() => setRowSelection({})}
        />
      )}

      {filtered.length === 0 ? (
        <div className="bg-card/50 border border-border rounded-xl p-6 text-center">
          <ShieldCheck className="size-6 text-muted-foreground/40 mx-auto mb-1.5" />
          <p className="text-[13px] text-muted-foreground">No QC results match this filter.</p>
        </div>
      ) : (
        <div className="space-y-0">
          <div className="rounded-md border border-border">
            <Table>
              <TableHeader>
                {table.getHeaderGroups().map((headerGroup) => (
                  <TableRow key={headerGroup.id}>
                    {headerGroup.headers.map((header) => (
                      <TableHead key={header.id}>
                        {header.isPlaceholder
                          ? null
                          : flexRender(
                              header.column.columnDef.header,
                              header.getContext()
                            )}
                      </TableHead>
                    ))}
                  </TableRow>
                ))}
              </TableHeader>
              <TableBody>
                {table.getRowModel().rows.length > 0 ? (
                  table.getRowModel().rows.map((row) => (
                    <TableRow
                      key={row.id}
                      data-state={row.getIsSelected() && "selected"}
                      className="cursor-pointer hover:bg-muted/50"
                      onClick={() => onReview(row.original)}
                    >
                      {row.getVisibleCells().map((cell) => (
                        <TableCell key={cell.id}>
                          {flexRender(
                            cell.column.columnDef.cell,
                            cell.getContext()
                          )}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))
                ) : (
                  <TableRow>
                    <TableCell
                      colSpan={columns.length}
                      className="h-24 text-center text-muted-foreground"
                    >
                      No QC results match this filter.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </div>
          <DataTablePagination table={table} />
        </div>
      )}
    </div>
  );
}

// ---- Main QC Tab ----

export function QcTab({ taskId }: { taskId: string }) {
  const navigate = useNavigate();
  const [filter, setFilter] = useState<QcFilter>("all");

  const { data: qcResults, isLoading: qcLoading } = useQcQueue({ task_id: taskId });
  const { data: reviewersData, isLoading: reviewersLoading } = useTaskQcReviewers(taskId);
  const distribute = useDistributeQcReviews(taskId);

  const reviewers = reviewersData?.reviewers ?? [];
  const results = qcResults ?? [];

  function handleDistribute() {
    distribute.mutate(undefined, {
      onSuccess: (data) => {
        if (data.total_distributed === 0) {
          toast.info(data.message ?? "No QC results to distribute");
        } else {
          toast.success(`Distributed ${data.total_distributed} QC reviews`);
        }
      },
      onError: (err) => toast.error(`Distribution failed: ${err.message}`),
    });
  }

  function handleReview(qc: QcResult) {
    const params = new URLSearchParams({
      task_id: taskId,
      filter,
    });
    navigate(`/qc/${qc.id}?${params.toString()}`);
  }

  return (
    <div className="space-y-6">
      {/* Summary bar */}
      {qcLoading ? (
        <Skeleton className="h-10" />
      ) : (
        <QcSummaryBar results={results} />
      )}

      {/* Actions */}
      <div className="flex items-center gap-3">
        <Button
          variant="highlight"
          onClick={handleDistribute}
          disabled={distribute.isPending || reviewers.length === 0}
        >
          <Send className="size-4 mr-1.5" />
          {distribute.isPending ? "Distributing..." : "Distribute QC"}
        </Button>
        {reviewers.length === 0 && (
          <p className="text-[12px] text-muted-foreground">
            Add QC reviewers below to enable distribution
          </p>
        )}
      </div>

      {/* Reviewer pool */}
      <ReviewerPool
        taskId={taskId}
        reviewers={reviewers}
        isLoading={reviewersLoading}
      />

      {/* Results table */}
      {qcLoading ? (
        <Skeleton className="h-64" />
      ) : (
        <QcResultsTable
          results={results}
          filter={filter}
          onFilterChange={setFilter}
          onReview={handleReview}
        />
      )}
    </div>
  );
}
