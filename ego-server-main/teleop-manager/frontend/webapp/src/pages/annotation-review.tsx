// Manager review queue page for approving/rejecting submitted annotations.

import { useNavigate } from "react-router-dom";
import { ReviewQueueTable } from "@/components/annotations/review-queue-table";
import { useReviewQueue } from "@/lib/api/annotation-assignments";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import type { ReviewQueueItem } from "@/lib/types";

export function AnnotationReviewPage() {
  const { data: items, isLoading } = useReviewQueue();
  const navigate = useNavigate();

  useBreadcrumb([
    { label: "Annotations", href: "/annotations/review" },
    { label: "Review" },
  ]);

  function handleReview(item: ReviewQueueItem) {
    navigate(
      `/annotations/editor/${item.episode_id}?taskId=${item.task_id}&assignmentId=${item.assignment_id}&from=annotations-review&review=true`,
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h1 className="font-serif text-[28px]">Review Annotations</h1>
        <p className="text-[13px] text-muted-foreground mt-1.5">
          Review and approve submitted annotations
        </p>
      </div>

      {/* Review table */}
      <ReviewQueueTable
        items={items ?? []}
        isLoading={isLoading}
        onReview={handleReview}
      />
    </div>
  );
}
