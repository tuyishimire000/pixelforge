// Focused QC review page for a single collection — shows only episodes assigned
// to the current user for that collection, enabling sequential same-task review.

import { useState, useMemo, useCallback } from "react";
import { useParams, useNavigate } from "react-router-dom";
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { DataTablePagination } from "@/components/data-table/data-table-pagination";
import { getQcColumns } from "@/components/qc/qc-columns";
import { QcBatchToolbar } from "@/components/qc/qc-batch-toolbar";
import { useQcQueue, useMyQcAssignments } from "@/lib/api/qc";
import type { QcResult } from "@/lib/types";
import { ArrowLeft, CheckCircle } from "lucide-react";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { useKeyboardShortcut } from "@/hooks/use-keyboard-shortcut";

type QcFilter = "incomplete" | "needs_review" | "flagged" | "approved" | "rejected";

export function QcCollectionReviewPage() {
  const { collectionId } = useParams<{ collectionId: string }>();
  const navigate = useNavigate();

  const { data: qcQueue, isLoading } = useQcQueue({
    collection_id: collectionId,
    assigned_to_me: true,
  });
  const { data: assignments } = useMyQcAssignments(collectionId);

  const [sorting, setSorting] = useState<SortingState>([]);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});
  const [filter, setFilter] = useState<QcFilter>("incomplete");

  // Derive summary from assignments
  const totalAssigned = assignments?.length ?? 0;
  const reviewedCount = useMemo(
    () => (assignments ?? []).filter((a) => a.status === "reviewed").length,
    [assignments],
  );
  const pendingCount = totalAssigned - reviewedCount;
  const pct = totalAssigned > 0 ? Math.round((reviewedCount / totalAssigned) * 100) : 0;

  // Get task/collection name from first assignment
  const taskName = assignments?.[0]?.task_name ?? "QC Review";
  const collectionName = assignments?.[0]?.collection_name;

  useBreadcrumb([
    { label: "My Assignments", href: "/my/assignments" },
    { label: taskName },
  ]);

  const columns = useMemo(() => getQcColumns(true), []);

  // Apply status filter
  const filteredData = useMemo(() => {
    const items = qcQueue ?? [];
    if (filter === "incomplete")
      return items.filter((item) => item.status === "needs_review" || item.status === "flagged");
    return items.filter((item) => item.status === filter);
  }, [qcQueue, filter]);

  const table = useReactTable({
    data: filteredData,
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

  // Find first incomplete episode for "Review next" button
  const firstIncomplete = useMemo(() => {
    const items = qcQueue ?? [];
    return items.find((item) => item.status === "needs_review" || item.status === "flagged");
  }, [qcQueue]);

  function handleRowClick(row: QcResult) {
    const params = new URLSearchParams();
    params.set("collection_id", collectionId!);
    params.set("assigned_to_me", "true");
    if (filter !== "incomplete") params.set("filter", filter);
    navigate(`/qc/${row.id}?${params.toString()}`);
  }

  function handleReviewNext() {
    if (!firstIncomplete) return;
    const params = new URLSearchParams();
    params.set("collection_id", collectionId!);
    params.set("assigned_to_me", "true");
    navigate(`/qc/${firstIncomplete.id}?${params.toString()}`);
  }

  // Keyboard shortcut: Enter opens the first incomplete episode for review
  const handleEnterReview = useCallback(() => {
    handleReviewNext();
  }, [firstIncomplete, collectionId]);

  useKeyboardShortcut("Enter", handleEnterReview, { enabled: !!firstIncomplete });
  useKeyboardShortcut("Escape", () => navigate("/my/assignments"));

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => navigate("/my/assignments")}
              className="-ml-2"
            >
              <ArrowLeft className="size-4" />
              Back
            </Button>
          </div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-serif font-bold">{taskName}</h1>
            <Badge variant="pill">QC Review</Badge>
          </div>
          {collectionName && collectionName !== taskName && (
            <p className="text-muted-foreground mt-0.5">{collectionName}</p>
          )}
        </div>

        {firstIncomplete && (
          <Button variant="highlight" onClick={handleReviewNext}>
            Review next
          </Button>
        )}
      </div>

      {/* Progress bar */}
      <div className="flex items-center gap-4">
        <Progress value={pct} className="flex-1 h-2" />
        <span className="text-sm text-muted-foreground whitespace-nowrap">
          {reviewedCount}/{totalAssigned} reviewed ({pct}%)
        </span>
      </div>

      {/* Summary badges + status tabs */}
      <div className="flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2">
          {pendingCount > 0 && (
            <Badge variant="pill" className="bg-orange-500/10 text-orange-600 dark:text-orange-400">
              {pendingCount} pending
            </Badge>
          )}
          <Badge variant="pill" className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
            {reviewedCount} reviewed
          </Badge>
        </div>

        <Tabs
          value={filter}
          onValueChange={(v) => setFilter(v as QcFilter)}
        >
          <TabsList>
            <TabsTrigger value="incomplete">Incomplete</TabsTrigger>
            <TabsTrigger value="needs_review">Needs Review</TabsTrigger>
            <TabsTrigger value="flagged">Flagged</TabsTrigger>
            <TabsTrigger value="approved">Approved</TabsTrigger>
            <TabsTrigger value="rejected">Rejected</TabsTrigger>
          </TabsList>
        </Tabs>
      </div>

      {/* Batch toolbar */}
      {selectedItems.length > 0 && (
        <QcBatchToolbar
          selectedItems={selectedItems}
          onComplete={() => setRowSelection({})}
        />
      )}

      {/* Table */}
      {isLoading ? (
        <div className="space-y-4">
          <div className="rounded-md border border-border">
            <Table>
              <TableHeader>
                <TableRow>
                  {Array.from({ length: 7 }).map((_, i) => (
                    <TableHead key={i}>
                      <Skeleton className="h-4 w-20" />
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {Array.from({ length: 8 }).map((_, rowIdx) => (
                  <TableRow key={rowIdx}>
                    {Array.from({ length: 7 }).map((_, colIdx) => (
                      <TableCell key={colIdx}>
                        <Skeleton className="h-4 w-full" />
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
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
                      onClick={() => handleRowClick(row.original)}
                      className="cursor-pointer"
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
                      <div className="flex flex-col items-center justify-center gap-2">
                        <CheckCircle className="size-8 text-muted-foreground/40" />
                        <span>
                          {filter === "incomplete"
                            ? "All reviews complete!"
                            : "No episodes match this filter."}
                        </span>
                      </div>
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </div>
          <DataTablePagination table={table} />
        </div>
      )}

      {/* Keyboard shortcut hints */}
      <div className="flex items-center justify-center gap-4 text-xs text-muted-foreground border-t border-border pt-3">
        {firstIncomplete && (
          <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">Enter</kbd> Review next</span>
        )}
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">Esc</kbd> Back</span>
      </div>
    </div>
  );
}
