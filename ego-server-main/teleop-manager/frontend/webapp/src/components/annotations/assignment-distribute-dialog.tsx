// Round-robin distribution dialog for assigning episodes to annotators.

import { useState, useMemo } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { useDistributeAnnotations } from "@/lib/api/annotation-assignments";
import { useUsers } from "@/lib/api/users";
import { useEpisodes } from "@/lib/api/collections";
import { toast } from "sonner";
import type { Episode, User } from "@/lib/types";

interface AssignmentDistributeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  taskId: string;
  collectionIds: string[];
}

export function AssignmentDistributeDialog({
  open,
  onOpenChange,
  taskId,
  collectionIds,
}: AssignmentDistributeDialogProps) {
  const distributeAnnotations = useDistributeAnnotations();
  const { data: allUsers, isLoading: usersLoading } = useUsers({
    role: "annotator",
  });
  const { data: operatorUsers, isLoading: operatorsLoading } = useUsers({
    role: "operator",
  });

  // Merge episode data from all collections for this task
  // We'll use the first collection as a demonstration; in practice the manager
  // can distribute from whichever collections they choose
  const firstCollectionId = collectionIds[0] ?? null;
  const { data: episodes, isLoading: episodesLoading } =
    useEpisodes(firstCollectionId);

  const [selectedEpisodeIds, setSelectedEpisodeIds] = useState<Set<string>>(
    new Set(),
  );
  const [selectedAnnotatorIds, setSelectedAnnotatorIds] = useState<Set<string>>(
    new Set(),
  );

  // Use annotators if available, otherwise fall back to operators
  const annotators = useMemo(() => {
    const a = allUsers ?? [];
    if (a.length > 0) return a;
    return operatorUsers ?? [];
  }, [allUsers, operatorUsers]);

  const isLoading = usersLoading || operatorsLoading || episodesLoading;

  // Only show completed episodes (eligible for annotation)
  const eligibleEpisodes = useMemo(
    () => (episodes ?? []).filter((ep) => ep.status === "completed"),
    [episodes],
  );

  const allEpisodesSelected =
    eligibleEpisodes.length > 0 &&
    eligibleEpisodes.every((ep) => selectedEpisodeIds.has(ep.id));

  const allAnnotatorsSelected =
    annotators.length > 0 &&
    annotators.every((u) => selectedAnnotatorIds.has(u.id));

  const episodesPerAnnotator =
    selectedAnnotatorIds.size > 0
      ? Math.ceil(selectedEpisodeIds.size / selectedAnnotatorIds.size)
      : 0;

  function toggleEpisode(id: string) {
    setSelectedEpisodeIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAllEpisodes() {
    if (allEpisodesSelected) {
      setSelectedEpisodeIds(new Set());
    } else {
      setSelectedEpisodeIds(new Set(eligibleEpisodes.map((ep) => ep.id)));
    }
  }

  function toggleAnnotator(id: string) {
    setSelectedAnnotatorIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAllAnnotators() {
    if (allAnnotatorsSelected) {
      setSelectedAnnotatorIds(new Set());
    } else {
      setSelectedAnnotatorIds(new Set(annotators.map((u) => u.id)));
    }
  }

  function handleDistribute() {
    if (selectedEpisodeIds.size === 0 || selectedAnnotatorIds.size === 0) {
      toast.error("Select at least one episode and one annotator");
      return;
    }

    distributeAnnotations.mutate(
      {
        episode_ids: Array.from(selectedEpisodeIds),
        annotator_ids: Array.from(selectedAnnotatorIds),
      },
      {
        onSuccess: (data) => {
          toast.success(
            `Distributed ${data.total_distributed} episodes to ${data.assignments.length} annotators`,
          );
          onOpenChange(false);
          setSelectedEpisodeIds(new Set());
          setSelectedAnnotatorIds(new Set());
        },
        onError: (err) => toast.error(`Distribution failed: ${err.message}`),
      },
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl max-h-[80vh] overflow-hidden">
        <DialogHeader>
          <DialogTitle>Distribute Episodes</DialogTitle>
          <DialogDescription>
            Select episodes and annotators for round-robin assignment.
          </DialogDescription>
        </DialogHeader>

        {isLoading ? (
          <div className="space-y-3 py-4">
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
          </div>
        ) : (
          <div className="flex-1 overflow-y-auto space-y-6">
            {/* Episode selection */}
            <div>
              <div className="flex items-center justify-between mb-2">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                  Episodes ({selectedEpisodeIds.size}/{eligibleEpisodes.length})
                </p>
                <label className="flex items-center gap-2 text-[12px] text-muted-foreground cursor-pointer">
                  <Checkbox
                    checked={allEpisodesSelected}
                    onCheckedChange={toggleAllEpisodes}
                  />
                  Select All
                </label>
              </div>

              <div className="border border-border rounded-lg max-h-[180px] overflow-y-auto">
                {eligibleEpisodes.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground p-3">
                    No completed episodes available.
                  </p>
                ) : (
                  eligibleEpisodes.map((ep: Episode) => (
                    <label
                      key={ep.id}
                      className="flex items-center gap-3 px-3 py-2 hover:bg-highlight-soft/50 cursor-pointer border-b border-border/50 last:border-0 text-[13px]"
                    >
                      <Checkbox
                        checked={selectedEpisodeIds.has(ep.id)}
                        onCheckedChange={() => toggleEpisode(ep.id)}
                      />
                      <span className="font-mono">#{ep.episode_index}</span>
                      <span className="text-muted-foreground text-[12px]">
                        {ep.duration_secs != null
                          ? `${ep.duration_secs.toFixed(1)}s`
                          : ""}
                      </span>
                    </label>
                  ))
                )}
              </div>
            </div>

            {/* Annotator selection */}
            <div>
              <div className="flex items-center justify-between mb-2">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                  Annotators ({selectedAnnotatorIds.size}/{annotators.length})
                </p>
                <label className="flex items-center gap-2 text-[12px] text-muted-foreground cursor-pointer">
                  <Checkbox
                    checked={allAnnotatorsSelected}
                    onCheckedChange={toggleAllAnnotators}
                  />
                  Select All
                </label>
              </div>

              <div className="border border-border rounded-lg max-h-[140px] overflow-y-auto">
                {annotators.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground p-3">
                    No annotators found. Assign the "annotator" role to users
                    first.
                  </p>
                ) : (
                  annotators.map((user: User) => (
                    <label
                      key={user.id}
                      className="flex items-center gap-3 px-3 py-2 hover:bg-highlight-soft/50 cursor-pointer border-b border-border/50 last:border-0 text-[13px]"
                    >
                      <Checkbox
                        checked={selectedAnnotatorIds.has(user.id)}
                        onCheckedChange={() => toggleAnnotator(user.id)}
                      />
                      <span>{user.display_name}</span>
                      <span className="text-muted-foreground text-[12px]">
                        {user.email}
                      </span>
                    </label>
                  ))
                )}
              </div>
            </div>

            {/* Distribution preview */}
            {selectedEpisodeIds.size > 0 && selectedAnnotatorIds.size > 0 && (
              <div className="bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-lg p-3 text-[13px]">
                <span className="text-muted-foreground">Estimated: </span>
                <span className="font-mono">~{episodesPerAnnotator}</span>
                <span className="text-muted-foreground">
                  {" "}
                  episodes per annotator
                </span>
              </div>
            )}
          </div>
        )}

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="highlight"
            disabled={
              selectedEpisodeIds.size === 0 ||
              selectedAnnotatorIds.size === 0 ||
              distributeAnnotations.isPending
            }
            onClick={handleDistribute}
          >
            {distributeAnnotations.isPending
              ? "Distributing..."
              : `Distribute ${selectedEpisodeIds.size} Episodes`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
