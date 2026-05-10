// Collections table scoped to a single task, with progress bars and resolved names.

import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Archive, ArchiveRestore, MoreHorizontal, Trash2 } from "lucide-react";
import { toast } from "sonner";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table/data-table";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { StatusDropdown } from "@/components/collections/status-dropdown";
import { OperatorDropdown } from "@/components/collections/operator-dropdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  useCollections,
  useArchiveCollection,
  useRestoreCollection,
  useDeleteCollection,
  useUsers,
  useStations,
} from "@/lib/api/collections";
import { PriorityBadge } from "@/components/priority-badge";
import type { Collection, CollectionStatus } from "@/lib/types";

interface TaskCollectionsTableProps {
  taskId: string;
  toolbarActions?: React.ReactNode;
}

function createTaskCollectionColumns(
  userNameMap: Map<string, string>,
  stationNameMap: Map<string, string>,
  onArchive: (id: string) => void,
  onRestore: (id: string) => void,
  onDelete: (collection: Collection) => void,
): ColumnDef<Collection, unknown>[] {
  return [
    {
      accessorKey: "name",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Name" />
      ),
      cell: ({ row }) => (
        <div className="flex items-center gap-2">
          <span className={`font-medium ${row.original.is_archived ? "opacity-50" : ""}`}>
            {row.original.name || "Untitled"}
          </span>
          {row.original.is_archived && (
            <Badge variant="inline" className="text-[10px] px-1.5 py-0">
              Archived
            </Badge>
          )}
        </div>
      ),
    },
    {
      accessorKey: "status",
      header: "Status",
      cell: ({ row }) => (
        <StatusDropdown
          collectionId={row.original.id}
          status={row.original.status as CollectionStatus}
          disabled={row.original.is_archived}
        />
      ),
      enableSorting: false,
    },
    {
      id: "progress",
      header: "Progress",
      cell: ({ row }) => {
        const { completed_episodes, target_episodes } = row.original;
        const pct =
          target_episodes > 0
            ? Math.round((completed_episodes / target_episodes) * 100)
            : 0;
        return (
          <div className={`flex items-center gap-2 min-w-[140px] ${row.original.is_archived ? "opacity-50" : ""}`}>
            <div className="flex-1 h-1.5 rounded-full bg-surface overflow-hidden">
              <div
                className="h-full rounded-full bg-highlight transition-all"
                style={{ width: `${pct}%` }}
              />
            </div>
            <span className="text-xs tabular-nums text-muted-foreground whitespace-nowrap">
              {completed_episodes}/{target_episodes}
            </span>
          </div>
        );
      },
      sortingFn: (a, b) => {
        const pctA =
          a.original.target_episodes > 0
            ? a.original.completed_episodes / a.original.target_episodes
            : 0;
        const pctB =
          b.original.target_episodes > 0
            ? b.original.completed_episodes / b.original.target_episodes
            : 0;
        return pctA - pctB;
      },
    },
    {
      id: "operators",
      header: "Operators",
      cell: ({ row }) => (
        <OperatorDropdown
          collectionId={row.original.id}
          assignedOperatorIds={row.original.assigned_operator_ids ?? []}
          userNameMap={userNameMap}
          disabled={row.original.is_archived}
        />
      ),
    },
    {
      id: "station",
      header: "Station",
      cell: ({ row }) => {
        const stationId = row.original.assigned_station_id;
        if (!stationId) {
          return <span className="text-muted-foreground">Unassigned</span>;
        }
        return (
          <span className="truncate max-w-[140px] inline-block">
            {stationNameMap.get(stationId) ?? stationId.slice(0, 8)}
          </span>
        );
      },
    },
    {
      accessorKey: "priority",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Priority" />
      ),
      cell: ({ row }) => (
        <PriorityBadge priority={row.original.priority} />
      ),
    },
    {
      accessorKey: "due_date",
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Due" />
      ),
      cell: ({ row }) => {
        const due = row.original.due_date;
        if (!due) {
          return <span className="text-muted-foreground">-</span>;
        }
        const date = new Date(due);
        const now = new Date();
        const diffDays = Math.ceil(
          (date.getTime() - now.getTime()) / 86_400_000,
        );
        const isOverdue = diffDays < 0;
        const label = date.toLocaleDateString(undefined, {
          month: "short",
          day: "numeric",
        });
        return (
          <span
            className={
              isOverdue
                ? "text-destructive text-[13px]"
                : "text-muted-foreground text-[13px]"
            }
          >
            {label}
          </span>
        );
      },
    },
    {
      id: "actions",
      header: "",
      cell: ({ row }) => {
        const c = row.original;
        return (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                className="size-8 p-0"
                onClick={(e) => e.stopPropagation()}
              >
                <MoreHorizontal className="size-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" onClick={(e) => e.stopPropagation()}>
              {c.is_archived ? (
                <DropdownMenuItem onClick={() => onRestore(c.id)}>
                  <ArchiveRestore className="size-4 mr-2" />
                  Restore
                </DropdownMenuItem>
              ) : (
                <DropdownMenuItem onClick={() => onArchive(c.id)}>
                  <Archive className="size-4 mr-2" />
                  Archive
                </DropdownMenuItem>
              )}
              <DropdownMenuItem
                className="text-destructive focus:text-destructive"
                onClick={() => onDelete(c)}
              >
                <Trash2 className="size-4 mr-2" />
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        );
      },
      enableSorting: false,
    },
  ];
}

export function TaskCollectionsTable({ taskId, toolbarActions }: TaskCollectionsTableProps) {
  const { data: collections, isLoading } = useCollections(true);
  const { data: users } = useUsers();
  const { data: stations } = useStations();
  const navigate = useNavigate();
  const archiveCollection = useArchiveCollection();
  const restoreCollection = useRestoreCollection();
  const deleteCollection = useDeleteCollection();

  const [showArchived, setShowArchived] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Collection | null>(null);

  const filtered = useMemo(
    () =>
      (collections ?? []).filter(
        (c) =>
          c.task_id === taskId &&
          c.name !== "__qc_reviewers__" &&
          (showArchived || !c.is_archived),
      ),
    [collections, taskId, showArchived],
  );

  const userNameMap = useMemo(() => {
    const map = new Map<string, string>();
    users?.forEach((u) => map.set(u.id, u.display_name));
    return map;
  }, [users]);

  const stationNameMap = useMemo(() => {
    const map = new Map<string, string>();
    stations?.forEach((s) => map.set(s.id, s.name));
    return map;
  }, [stations]);

  function handleArchive(id: string) {
    archiveCollection.mutate(id, {
      onSuccess: () => toast.success("Collection archived"),
      onError: (err) => toast.error(err.message),
    });
  }

  function handleRestore(id: string) {
    restoreCollection.mutate(id, {
      onSuccess: () => toast.success("Collection restored"),
      onError: (err) => toast.error(err.message),
    });
  }

  function handleDeleteConfirm() {
    if (!deleteTarget) return;
    deleteCollection.mutate(deleteTarget.id, {
      onSuccess: () => {
        toast.success("Collection deleted");
        setDeleteTarget(null);
      },
      onError: (err) => {
        toast.error(err.message);
        setDeleteTarget(null);
      },
    });
  }

  const columns = useMemo(
    () =>
      createTaskCollectionColumns(
        userNameMap,
        stationNameMap,
        handleArchive,
        handleRestore,
        setDeleteTarget,
      ),
    [userNameMap, stationNameMap],
  );

  function handleRowClick(collection: Collection) {
    navigate(`/collections/${collection.id}?from_task=${taskId}`);
  }

  const archivedCount = (collections ?? []).filter(
    (c) => c.task_id === taskId && c.is_archived && c.name !== "__qc_reviewers__",
  ).length;

  return (
    <>
      <DataTable
        columns={columns}
        data={filtered}
        isLoading={isLoading}
        onRowClick={handleRowClick}
        filterColumn="name"
        filterPlaceholder="Filter collections..."
        toolbarActions={
          <div className="flex items-center gap-3">
            {archivedCount > 0 && (
              <label className="flex items-center gap-2 text-sm text-muted-foreground cursor-pointer">
                <Checkbox
                  checked={showArchived}
                  onCheckedChange={(v) => setShowArchived(!!v)}
                />
                Show archived ({archivedCount})
              </label>
            )}
            {toolbarActions}
          </div>
        }
      />

      {/* Delete confirmation */}
      <AlertDialog
        open={!!deleteTarget}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete collection?</AlertDialogTitle>
            <AlertDialogDescription>
              This will permanently delete &ldquo;{deleteTarget?.name || "Untitled"}&rdquo;.
              This action cannot be undone. Collections with episodes or trials cannot be deleted.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDeleteConfirm}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
