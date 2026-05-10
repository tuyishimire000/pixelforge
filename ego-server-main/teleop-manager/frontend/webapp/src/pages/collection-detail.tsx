// Full-page collection detail view.

import { useMemo, useState } from "react";
import { useParams, useSearchParams, useNavigate, Link } from "react-router-dom";
import { Archive, ArchiveRestore, ArrowLeft, ExternalLink, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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
import { StatusDropdown } from "@/components/collections/status-dropdown";
import { OperatorDropdown } from "@/components/collections/operator-dropdown";
import { DataTable } from "@/components/data-table/data-table";
import { getEpisodeColumns } from "@/components/collections/episode-columns";
import { createSelectColumn } from "@/components/data-table/select-column";
import {
  useCollection,
  useUpdateCollection,
  useArchiveCollection,
  useRestoreCollection,
  useDeleteCollection,
  useEpisodes,
  useDiscardEpisode,
  useUsers,
  useStations,
  useTasks,
} from "@/lib/api/collections";
import { PriorityBadge } from "@/components/priority-badge";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import type { CollectionStatus, Episode } from "@/lib/types";
import type { RowSelectionState } from "@tanstack/react-table";

export function CollectionDetailPage() {
  const { collectionId } = useParams<{ collectionId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const fromTask = searchParams.get("from_task");

  const { data: collection, isLoading } = useCollection(collectionId ?? null);
  const updateCollection = useUpdateCollection();
  const archiveCollection = useArchiveCollection();
  const restoreCollection = useRestoreCollection();
  const deleteCollection = useDeleteCollection();
  const { data: episodes, isLoading: episodesLoading } = useEpisodes(collectionId ?? null);
  const discardEpisode = useDiscardEpisode();
  const { data: users } = useUsers();
  const { data: stations } = useStations();
  const { data: tasks } = useTasks();

  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});
  const [discardTarget, setDiscardTarget] = useState<Episode[] | null>(null);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);

  const approvedStations =
    stations?.filter((s) => s.approval_status === "approved") ?? [];
  const task = tasks?.find((t) => t.id === collection?.task_id);
  const isArchived = collection?.is_archived ?? false;

  useBreadcrumb(
    collection
      ? task
        ? [
            { label: "Tasks", href: "/tasks" },
            { label: task.name, href: `/tasks/${task.id}` },
            { label: collection.name || "Untitled Collection" },
          ]
        : [
            { label: "Collections", href: "/collections" },
            { label: collection.name || "Untitled Collection" },
          ]
      : [],
  );

  const userNameMap = useMemo(() => {
    const map = new Map<string, string>();
    users?.forEach((u) => map.set(u.id, u.display_name));
    return map;
  }, [users]);

  // Filter out discarded episodes for display, sorted by episode_index
  const visibleEpisodes = useMemo(
    () =>
      (episodes ?? [])
        .filter((e) => e.status !== "discarded")
        .sort((a, b) => a.episode_index - b.episode_index),
    [episodes],
  );

  const episodeColumns = useMemo(
    () => [createSelectColumn<Episode>(), ...getEpisodeColumns()],
    [],
  );

  const selectedEpisodes = useMemo(() => {
    return Object.keys(rowSelection)
      .filter((idx) => rowSelection[idx])
      .map((idx) => visibleEpisodes[Number(idx)])
      .filter((e): e is Episode => e != null);
  }, [rowSelection, visibleEpisodes]);

  function handleDiscardSelected() {
    const discardable = selectedEpisodes.filter(
      (e): e is Episode => e != null && (e.status === "completed" || e.status === "flagged"),
    );
    if (discardable.length === 0) {
      toast.error("No discardable episodes selected. Only completed or flagged episodes can be discarded.");
      return;
    }
    setDiscardTarget(discardable);
  }

  async function confirmDiscard() {
    if (!discardTarget) return;
    try {
      await Promise.all(
        discardTarget.map((e) => discardEpisode.mutateAsync(e.id)),
      );
      toast.success(
        `Discarded ${discardTarget.length} episode${discardTarget.length > 1 ? "s" : ""}`,
      );
      setRowSelection({});
    } catch {
      toast.error("Failed to discard some episodes");
    } finally {
      setDiscardTarget(null);
    }
  }

  function handleArchive() {
    if (!collection) return;
    archiveCollection.mutate(collection.id, {
      onSuccess: () => toast.success("Collection archived"),
      onError: (err) => toast.error(err.message),
    });
  }

  function handleRestore() {
    if (!collection) return;
    restoreCollection.mutate(collection.id, {
      onSuccess: () => toast.success("Collection restored"),
      onError: (err) => toast.error(err.message),
    });
  }

  function handleDelete() {
    if (!collection) return;
    deleteCollection.mutate(collection.id, {
      onSuccess: () => {
        toast.success("Collection deleted");
        handleBack();
      },
      onError: (err) => {
        toast.error(err.message);
        setDeleteDialogOpen(false);
      },
    });
  }

  function handleBack() {
    if (fromTask) {
      navigate(`/tasks/${fromTask}`);
    } else if (collection?.task_id) {
      navigate(`/tasks/${collection.task_id}`);
    } else {
      navigate("/collections");
    }
  }

  if (isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  if (!collection) {
    return (
      <div className="flex flex-col items-center justify-center h-[50vh] gap-3 text-muted-foreground">
        <span>Collection not found.</span>
        <Button variant="outline" onClick={handleBack}>
          <ArrowLeft className="size-4" />
          Back
        </Button>
      </div>
    );
  }

  const progressPercent =
    collection.target_episodes > 0
      ? Math.round(
          (collection.completed_episodes / collection.target_episodes) * 100,
        )
      : 0;

  const assignedOperatorIds = collection.assigned_operator_ids ?? [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center gap-3">
        <Button variant="ghost" size="sm" onClick={handleBack}>
          <ArrowLeft className="size-4" />
          Back
        </Button>
        <div className="flex items-center gap-2">
          <h1 className="text-2xl font-serif font-bold">
            {collection.name || "Untitled Collection"}
          </h1>
          {isArchived && (
            <Badge variant="inline" className="text-xs">
              Archived
            </Badge>
          )}
          <StatusDropdown
            collectionId={collection.id}
            status={collection.status as CollectionStatus}
            disabled={isArchived}
          />
        </div>
        <div className="ml-auto flex items-center gap-2">
          {isArchived ? (
            <Button
              variant="outline"
              size="sm"
              onClick={handleRestore}
              disabled={restoreCollection.isPending}
            >
              <ArchiveRestore className="size-4" />
              Restore
            </Button>
          ) : (
            <Button
              variant="outline"
              size="sm"
              onClick={handleArchive}
              disabled={archiveCollection.isPending}
            >
              <Archive className="size-4" />
              Archive
            </Button>
          )}
          <Button
            variant="outline"
            size="sm"
            className="text-destructive hover:text-destructive"
            onClick={() => setDeleteDialogOpen(true)}
          >
            <Trash2 className="size-4" />
            Delete
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Main info card */}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Collection Info</CardTitle>
          </CardHeader>
          <CardContent className="space-y-6">
            {/* Progress */}
            <div className="space-y-2">
              <Label className="text-[11px] uppercase tracking-wider text-muted-foreground">
                Progress
              </Label>
              <div className="flex items-center gap-3">
                <div className="flex-1 h-2 rounded-full bg-surface overflow-hidden">
                  <div
                    className="h-full rounded-full bg-highlight transition-all"
                    style={{ width: `${Math.min(100, progressPercent)}%` }}
                  />
                </div>
                <span className="text-sm tabular-nums text-muted-foreground">
                  {collection.completed_episodes}/{collection.target_episodes}{" "}
                  ({progressPercent}%)
                </span>
              </div>
            </div>

            <Separator />

            {/* Operators */}
            <div className="space-y-2">
              <Label className="text-[11px] uppercase tracking-wider text-muted-foreground">
                Assigned Operators
              </Label>
              <div>
                <OperatorDropdown
                  collectionId={collection.id}
                  assignedOperatorIds={assignedOperatorIds}
                  userNameMap={userNameMap}
                  disabled={isArchived}
                />
              </div>
            </div>

            <Separator />

            {/* Station */}
            <div className="space-y-2">
              <Label className="text-[11px] uppercase tracking-wider text-muted-foreground">
                Station
              </Label>
              <Select
                value={collection.assigned_station_id ?? "unassigned"}
                onValueChange={(value) => {
                  updateCollection.mutate({
                    id: collection.id,
                    assigned_station_id:
                      value === "unassigned" ? null : value,
                  });
                }}
                disabled={isArchived}
              >
                <SelectTrigger className="max-w-xs">
                  <SelectValue placeholder="Select station" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="unassigned">Unassigned</SelectItem>
                  {approvedStations.map((st) => (
                    <SelectItem key={st.id} value={st.id}>
                      {st.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </CardContent>
        </Card>

        {/* Sidebar */}
        <div className="space-y-6">
          {/* Metadata */}
          <Card>
            <CardHeader>
              <CardTitle>Details</CardTitle>
            </CardHeader>
            <CardContent>
              <dl className="space-y-3 text-sm">
                {task && (
                  <>
                    <dt className="text-muted-foreground">Task</dt>
                    <dd className="flex items-center gap-2">
                      <Link
                        to={`/tasks/${task.id}`}
                        className="text-highlight hover:underline"
                      >
                        {task.name}
                      </Link>
                      <Link
                        to={`/tasks/${task.id}`}
                        className="text-xs text-muted-foreground hover:text-highlight hover:underline"
                      >
                        View Task →
                      </Link>
                    </dd>
                  </>
                )}
                <dt className="text-muted-foreground">Dataset</dt>
                <dd>{collection.dataset_name || "-"}</dd>
                <dt className="text-muted-foreground">Priority</dt>
                <dd><PriorityBadge priority={collection.priority} /></dd>
                <dt className="text-muted-foreground">Due Date</dt>
                <dd>
                  {collection.due_date
                    ? new Date(collection.due_date).toLocaleDateString()
                    : "-"}
                </dd>
                <dt className="text-muted-foreground">Created</dt>
                <dd>{new Date(collection.created_at).toLocaleDateString()}</dd>
              </dl>
            </CardContent>
          </Card>

          {/* QC summary */}
          <Card>
            <CardHeader>
              <CardTitle>QC</CardTitle>
            </CardHeader>
            <CardContent>
              <Link
                to={`/qc?collection_id=${collection.id}`}
                className="inline-flex items-center gap-1.5 text-sm text-highlight hover:underline"
              >
                View QC results
                <ExternalLink className="size-3.5" />
              </Link>
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Episodes table */}
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle>
            Episodes{" "}
            {!episodesLoading && (
              <span className="text-muted-foreground font-normal text-sm">
                ({visibleEpisodes.length})
              </span>
            )}
          </CardTitle>
          {selectedEpisodes.length > 0 && (
            <Button
              variant="outline"
              size="sm"
              onClick={handleDiscardSelected}
              disabled={discardEpisode.isPending}
            >
              <Trash2 className="size-4 mr-1.5" />
              Discard {selectedEpisodes.length} selected
            </Button>
          )}
        </CardHeader>
        <CardContent>
          <DataTable
            columns={episodeColumns}
            data={visibleEpisodes}
            isLoading={episodesLoading}
            enableRowSelection
            rowSelection={rowSelection}
            onRowSelectionChange={setRowSelection}
            pageSize={20}
          />
        </CardContent>
      </Card>

      {/* Discard confirmation */}
      <AlertDialog
        open={!!discardTarget}
        onOpenChange={(open) => !open && setDiscardTarget(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Discard {discardTarget?.length} episode
              {(discardTarget?.length ?? 0) > 1 ? "s" : ""}?
            </AlertDialogTitle>
            <AlertDialogDescription>
              {(discardTarget?.length ?? 0) === 1
                ? `Episode #${discardTarget?.[0]?.episode_index} will be marked as discarded. This will decrement the collection's completed count.`
                : `Episodes ${discardTarget?.map((e) => `#${e.episode_index}`).join(", ")} will be marked as discarded. This will decrement the collection's completed count.`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={confirmDiscard}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              Discard
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Delete confirmation */}
      <AlertDialog
        open={deleteDialogOpen}
        onOpenChange={setDeleteDialogOpen}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete collection?</AlertDialogTitle>
            <AlertDialogDescription>
              This will permanently delete &ldquo;{collection.name || "Untitled"}&rdquo;.
              This action cannot be undone. Collections with episodes or trials cannot be deleted.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDelete}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
