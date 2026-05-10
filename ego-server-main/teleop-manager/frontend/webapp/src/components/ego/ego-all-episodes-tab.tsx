// All episodes tab: cross-dataset listing with filters, multi-select, and batch actions.
// Embedded in the datasets page as a tab.

import { useState } from "react";
import { Link } from "react-router-dom";
import {
  type ColumnDef,
  type RowSelectionState,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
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
import { useGlobalEgoEpisodes, useEgoDatasets } from "@/lib/api/ego";
import type { EgoEpisodeListItem } from "@/lib/types";

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

const columns: ColumnDef<EgoEpisodeListItem, unknown>[] = [
  {
    id: "select",
    header: ({ table }) => (
      <Checkbox
        checked={
          table.getIsAllPageRowsSelected() ||
          (table.getIsSomePageRowsSelected() && "indeterminate")
        }
        onCheckedChange={(value) => table.toggleAllPageRowsSelected(!!value)}
        aria-label="Select all"
        onClick={(e) => e.stopPropagation()}
      />
    ),
    cell: ({ row }) => (
      <Checkbox
        checked={row.getIsSelected()}
        onCheckedChange={(value) => row.toggleSelected(!!value)}
        aria-label="Select row"
        onClick={(e) => e.stopPropagation()}
      />
    ),
    enableSorting: false,
    enableHiding: false,
  },
  {
    accessorKey: "session_name",
    header: "Name",
    cell: ({ row }) => {
      const ep = row.original;
      return (
        <Link
          to={`/ego/episodes/${ep.id}`}
          className="text-sm font-medium hover:underline truncate block max-w-[200px]"
        >
          {ep.session_name || ep.filename}
        </Link>
      );
    },
  },
  {
    accessorKey: "dataset_name",
    header: "Dataset",
    cell: ({ row }) => {
      const ep = row.original;
      return ep.dataset_name ? (
        <Link
          to={`/ego/${ep.dataset_id}`}
          className="text-sm text-muted-foreground hover:underline truncate block max-w-[150px]"
        >
          {ep.dataset_name}
        </Link>
      ) : (
        <span className="text-sm text-muted-foreground">—</span>
      );
    },
  },
  {
    accessorKey: "duration_s",
    header: "Duration",
    cell: ({ row }) => (
      <span className="text-sm tabular-nums">{formatDuration(row.original.duration_s)}</span>
    ),
  },
  {
    accessorKey: "proxy_status",
    header: "Proxy",
    cell: ({ row }) => {
      const s = row.original.proxy_status;
      return (
        <span className={`text-xs capitalize ${s === "ready" ? "text-emerald-600 dark:text-emerald-400" : s === "failed" ? "text-destructive" : "text-muted-foreground"}`}>
          {s}
        </span>
      );
    },
  },
  {
    accessorKey: "segment_count",
    header: "Segments",
    cell: ({ row }) => (
      <span className="text-sm tabular-nums">{row.original.segment_count}</span>
    ),
  },
  {
    accessorKey: "created_at",
    header: "Created",
    cell: ({ row }) => (
      <span className="text-xs text-muted-foreground">
        {new Date(row.original.created_at).toLocaleDateString()}
      </span>
    ),
  },
];

export function EgoAllEpisodesTab() {
  const [datasetFilter, setDatasetFilter] = useState<string | undefined>();
  const [statusFilter, setStatusFilter] = useState<string | undefined>();
  const [proxyFilter, setProxyFilter] = useState<string | undefined>();
  const [needsSegments, setNeedsSegments] = useState<boolean | undefined>();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  const { data: datasets = [] } = useEgoDatasets();
  const { data, isLoading } = useGlobalEgoEpisodes({
    dataset_id: datasetFilter,
    episode_status: statusFilter,
    proxy_status: proxyFilter,
    has_segments: needsSegments === undefined ? undefined : !needsSegments,
    search: search || undefined,
    page,
    page_size: 50,
  });

  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / 50));

  const table = useReactTable({
    data: items,
    columns,
    getCoreRowModel: getCoreRowModel(),
    enableRowSelection: true,
    onRowSelectionChange: (updater) => {
      const next = typeof updater === "function" ? updater(rowSelection) : updater;
      setRowSelection(next);
    },
    state: { rowSelection },
    getRowId: (row) => row.id,
  });

  const handleFilterChange = <T,>(setter: (v: T) => void) => (val: T) => {
    setter(val);
    setPage(1);
    setRowSelection({});
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-end">
        <span className="text-sm text-muted-foreground tabular-nums">
          {total > 0
            ? `Showing ${(page - 1) * 50 + 1}–${Math.min(page * 50, total)} of ${total.toLocaleString()}`
            : "No episodes"}
        </span>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <Select
          value={datasetFilter ?? "all"}
          onValueChange={(v) => handleFilterChange(setDatasetFilter)(v === "all" ? undefined : v)}
        >
          <SelectTrigger className="h-8 w-[180px]">
            <SelectValue placeholder="All datasets" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All datasets</SelectItem>
            {datasets.map((ds) => (
              <SelectItem key={ds.id} value={ds.id}>{ds.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={statusFilter ?? "all"}
          onValueChange={(v) => handleFilterChange(setStatusFilter)(v === "all" ? undefined : v)}
        >
          <SelectTrigger className="h-8 w-[140px]">
            <SelectValue placeholder="All statuses" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All statuses</SelectItem>
            {["uploading", "uploaded", "processing", "processed", "failed", "archived"].map((s) => (
              <SelectItem key={s} value={s}>{s}</SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select
          value={proxyFilter ?? "all"}
          onValueChange={(v) => handleFilterChange(setProxyFilter)(v === "all" ? undefined : v)}
        >
          <SelectTrigger className="h-8 w-[130px]">
            <SelectValue placeholder="All proxy" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All proxy</SelectItem>
            {["pending", "generating", "ready", "failed"].map((s) => (
              <SelectItem key={s} value={s}>{s}</SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Button
          size="sm"
          variant={needsSegments ? "default" : "outline"}
          onClick={() =>
            handleFilterChange(setNeedsSegments)(needsSegments ? undefined : true)
          }
        >
          Needs segments
        </Button>

        <Input
          placeholder="Search name…"
          value={search}
          onChange={(e) => handleFilterChange(setSearch)(e.target.value)}
          className="h-8 w-[180px]"
        />
      </div>

      {/* Table */}
      {isLoading ? (
        <div className="space-y-2">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : (
        <div className="rounded-md border border-border">
          <Table>
            <TableHeader>
              {table.getHeaderGroups().map((headerGroup) => (
                <TableRow key={headerGroup.id}>
                  {headerGroup.headers.map((header) => (
                    <TableHead key={header.id}>
                      {header.isPlaceholder
                        ? null
                        : flexRender(header.column.columnDef.header, header.getContext())}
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
                    data-state={row.getIsSelected() ? "selected" : undefined}
                  >
                    {row.getVisibleCells().map((cell) => (
                      <TableCell key={cell.id}>
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </TableCell>
                    ))}
                  </TableRow>
                ))
              ) : (
                <TableRow>
                  <TableCell colSpan={columns.length} className="h-24 text-center text-muted-foreground">
                    No episodes found.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      )}

      {/* Pagination */}
      <div className="flex items-center justify-end gap-4">
        <span className="text-sm text-muted-foreground">
          Page {page} of {totalPages}
        </span>
        <div className="flex items-center gap-1">
          <Button
            variant="outline"
            size="icon-sm"
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page <= 1}
          >
            <ChevronLeft className="size-4" />
          </Button>
          <Button
            variant="outline"
            size="icon-sm"
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            disabled={page >= totalPages}
          >
            <ChevronRight className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
