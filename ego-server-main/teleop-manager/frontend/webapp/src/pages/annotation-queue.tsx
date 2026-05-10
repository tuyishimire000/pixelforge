// Annotator queue page: personal assignment queue grouped by task.

import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { Skeleton } from "@/components/ui/skeleton";
import { AnnotatorQueueTable } from "@/components/annotations/annotator-queue-table";
import {
  useMyAnnotationQueue,
  useUpdateAssignment,
} from "@/lib/api/annotation-assignments";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import type { AnnotatorQueueItem } from "@/lib/types";

export function AnnotationQueuePage() {
  const { data: groups, isLoading } = useMyAnnotationQueue();
  const navigate = useNavigate();
  const updateAssignment = useUpdateAssignment();

  useBreadcrumb([{ label: "My Annotations" }]);

  // Summary stats computed from queue data
  const stats = useMemo(() => {
    if (!groups) return { total: 0, inProgress: 0, submitted: 0, verified: 0 };

    let total = 0;
    let inProgress = 0;
    let submitted = 0;
    let verified = 0;

    for (const g of groups) {
      verified += g.done;
      for (const item of g.items) {
        total += 1;
        if (item.status === "in_progress") inProgress += 1;
        if (item.status === "submitted") submitted += 1;
      }
    }
    total += verified;

    return { total, inProgress, submitted, verified };
  }, [groups]);

  function handleEpisodeClick(assignment: AnnotatorQueueItem) {
    // Transition to in_progress if currently assigned
    if (assignment.status === "assigned") {
      updateAssignment.mutate({
        id: assignment.id,
        status: "in_progress",
      });
    }

    // Navigate to the annotation editor with task_id as query param
    navigate(
      `/annotations/editor/${assignment.episode_id}?taskId=${assignment.task_id}`,
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h1 className="font-serif text-[28px]">My Annotations</h1>
        <p className="text-[13px] text-muted-foreground mt-1.5">
          Episodes assigned to you for annotation
        </p>
      </div>

      {/* Summary stat cards */}
      {isLoading ? (
        <div className="grid grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-20 rounded-xl" />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <StatCard label="Total Assigned" value={stats.total} />
          <StatCard label="In Progress" value={stats.inProgress} />
          <StatCard label="Submitted" value={stats.submitted} />
          <StatCard label="Verified" value={stats.verified} />
        </div>
      )}

      {/* Queue table */}
      <AnnotatorQueueTable
        groups={groups ?? []}
        isLoading={isLoading}
        onEpisodeClick={handleEpisodeClick}
      />
    </div>
  );
}

function StatCard({ label, value }: { label: string; value: number }) {
  return (
    <div className="bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-4">
      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
        {label}
      </p>
      <p className="font-mono text-[28px] font-light mt-1">{value}</p>
    </div>
  );
}
