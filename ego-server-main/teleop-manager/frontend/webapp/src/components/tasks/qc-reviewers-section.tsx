// QC reviewer management and episode distribution controls.

import { useState } from "react";
import { toast } from "sonner";
import { Loader2, Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Checkbox } from "@/components/ui/checkbox";
import { useTaskReviewers, useSetTaskReviewers, useRemoveTaskReviewer } from "@/lib/api/tasks";
import { useUsers } from "@/lib/api/collections";
import { useDistributeQc } from "@/lib/api/qc";
import { cn } from "@/lib/utils";
import type { QcDistributeResponse, User as UserType } from "@/lib/types";

export function QcReviewersSection({ taskId, qcConfig }: { taskId: string; qcConfig: Record<string, unknown> | null }) {
  const { data: reviewerData, isLoading: reviewersLoading } = useTaskReviewers(taskId);
  const { data: allUsers } = useUsers();
  const setReviewers = useSetTaskReviewers();
  const removeReviewer = useRemoveTaskReviewer();
  const distribute = useDistributeQc();
  const [result, setResult] = useState<QcDistributeResponse | null>(null);
  const [addingReviewers, setAddingReviewers] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const reviewers = reviewerData?.reviewers ?? [];
  const existingIds = new Set(reviewers.map((r) => r.id));

  // Available users to add (active users not already reviewers)
  const availableUsers = (allUsers ?? []).filter(
    (u: UserType) => u.is_active && !existingIds.has(u.id),
  );

  const toggleUser = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleAddReviewers = () => {
    const allIds = [...Array.from(existingIds), ...Array.from(selectedIds)];
    setReviewers.mutate(
      { taskId, reviewerIds: allIds },
      {
        onSuccess: () => {
          toast.success(`Added ${selectedIds.size} reviewer(s)`);
          setAddingReviewers(false);
          setSelectedIds(new Set());
        },
        onError: (err) => toast.error(err.message),
      },
    );
  };

  const handleRemove = (userId: string, name: string) => {
    removeReviewer.mutate(
      { taskId, userId },
      {
        onSuccess: () => toast.success(`Removed ${name}`),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  const handleDistribute = async () => {
    try {
      const res = await distribute.mutateAsync(taskId);
      setResult(res);
      toast.success(`Distributed ${res.total_distributed} episodes`);
    } catch (err) {
      toast.error("Distribution failed", {
        description: err instanceof Error ? err.message : "Unknown error",
      });
    }
  };

  return (
    <div className="space-y-6">
      {/* Reviewer Management */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="text-base">Reviewers</CardTitle>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setAddingReviewers(!addingReviewers);
                setSelectedIds(new Set());
              }}
            >
              {addingReviewers ? (
                <>
                  <X className="size-4" />
                  Cancel
                </>
              ) : (
                <>
                  <Plus className="size-4" />
                  Add Reviewers
                </>
              )}
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {addingReviewers && (
            <div className="space-y-3 border rounded-lg p-3">
              <div className="flex items-center justify-between">
                <p className="text-sm font-medium">
                  Select users{" "}
                  <span className="text-muted-foreground font-normal">
                    ({selectedIds.size} selected)
                  </span>
                </p>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-6 text-xs"
                    onClick={() =>
                      setSelectedIds(new Set(availableUsers.map((u: UserType) => u.id)))
                    }
                  >
                    All
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-6 text-xs"
                    onClick={() => setSelectedIds(new Set())}
                  >
                    None
                  </Button>
                </div>
              </div>
              <div className="space-y-1 overflow-y-auto max-h-[200px] rounded-md border border-border p-2">
                {availableUsers.length === 0 ? (
                  <p className="text-sm text-muted-foreground py-4 text-center">
                    No available users to add.
                  </p>
                ) : (
                  availableUsers.map((u: UserType) => (
                    <label
                      key={u.id}
                      className={cn(
                        "flex items-center gap-3 px-2 py-1.5 rounded-md cursor-pointer transition-colors",
                        selectedIds.has(u.id)
                          ? "bg-highlight-soft"
                          : "hover:bg-hover",
                      )}
                    >
                      <Checkbox
                        checked={selectedIds.has(u.id)}
                        onCheckedChange={() => toggleUser(u.id)}
                      />
                      <div className="min-w-0 flex-1">
                        <span className="text-sm font-medium">{u.display_name}</span>
                        <span className="text-xs text-muted-foreground ml-2">{u.email}</span>
                      </div>
                    </label>
                  ))
                )}
              </div>
              <Button
                size="sm"
                variant="highlight"
                disabled={selectedIds.size === 0 || setReviewers.isPending}
                onClick={handleAddReviewers}
              >
                {setReviewers.isPending && <Loader2 className="size-4 animate-spin" />}
                Add {selectedIds.size} Reviewer{selectedIds.size !== 1 ? "s" : ""}
              </Button>
            </div>
          )}

          {reviewersLoading ? (
            <Skeleton className="h-20" />
          ) : reviewers.length === 0 ? (
            <p className="text-sm text-muted-foreground py-4 text-center">
              No reviewers assigned yet. Add reviewers to enable episode distribution.
            </p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-muted-foreground">
                  <th className="py-2">Name</th>
                  <th className="py-2">Email</th>
                  <th className="py-2 text-right">Assigned</th>
                  <th className="py-2 text-right">Reviewed</th>
                  <th className="py-2 w-10" />
                </tr>
              </thead>
              <tbody>
                {reviewers.map((r) => (
                  <tr key={r.id} className="border-b">
                    <td className="py-2">{r.display_name}</td>
                    <td className="py-2 text-muted-foreground">{r.email}</td>
                    <td className="py-2 text-right">{r.assigned_count}</td>
                    <td className="py-2 text-right">{r.reviewed_count}</td>
                    <td className="py-2">
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-6 w-6 p-0 text-muted-foreground hover:text-destructive"
                        onClick={() => handleRemove(r.id, r.display_name)}
                        disabled={removeReviewer.isPending}
                      >
                        <X className="size-3.5" />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>

      {/* Distribution Controls */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Distribution</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {qcConfig && (
            <div className="text-sm text-muted-foreground">
              <p>Filter: <Badge variant="chip">{String(qcConfig.qc_filter ?? "unreviewed")}</Badge></p>
              <p>Source tasks: {Array.isArray(qcConfig.source_task_ids) ? qcConfig.source_task_ids.length : 0}</p>
            </div>
          )}
          <Button
            onClick={handleDistribute}
            disabled={distribute.isPending || reviewers.length === 0}
            variant="highlight"
          >
            {distribute.isPending && <Loader2 className="size-4 animate-spin" />}
            Distribute Episodes
          </Button>
          {reviewers.length === 0 && (
            <p className="text-xs text-muted-foreground">
              Add reviewers above before distributing.
            </p>
          )}
          {result && (
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <p className="text-muted-foreground">Distributed</p>
                  <p className="text-lg font-semibold">{result.total_distributed}</p>
                </div>
                <div>
                  <p className="text-muted-foreground">Unassignable</p>
                  <p className="text-lg font-semibold">{result.total_unassignable}</p>
                </div>
              </div>
              {result.reviewers.length > 0 && (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-left text-muted-foreground">
                      <th className="py-1">Reviewer</th>
                      <th className="py-1">Assigned</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.reviewers.map((r) => (
                      <tr key={r.reviewer_id} className="border-b">
                        <td className="py-1">{r.reviewer_name}</td>
                        <td className="py-1">{r.assigned_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
