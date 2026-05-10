// Manager review queue table with approve/reject actions.

import { useState } from "react";
import { CheckCircle, XCircle, FileText } from "lucide-react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { useUpdateAssignment } from "@/lib/api/annotation-assignments";
import { toast } from "sonner";
import type { ReviewQueueItem } from "@/lib/types";

interface ReviewQueueTableProps {
  items: ReviewQueueItem[];
  isLoading: boolean;
  onReview: (item: ReviewQueueItem) => void;
}

export function ReviewQueueTable({
  items,
  isLoading,
  onReview,
}: ReviewQueueTableProps) {
  const updateAssignment = useUpdateAssignment();
  const [rejectItem, setRejectItem] = useState<ReviewQueueItem | null>(null);
  const [rejectionNotes, setRejectionNotes] = useState("");

  function handleApprove(item: ReviewQueueItem) {
    updateAssignment.mutate(
      { id: item.assignment_id, status: "verified" },
      {
        onSuccess: () => toast.success("Annotation approved"),
        onError: (err) => toast.error(`Failed to approve: ${err.message}`),
      },
    );
  }

  function handleRejectSubmit() {
    if (!rejectItem) return;
    updateAssignment.mutate(
      {
        id: rejectItem.assignment_id,
        status: "rejected",
        rejection_notes: rejectionNotes || undefined,
      },
      {
        onSuccess: () => {
          toast.success("Annotation rejected");
          setRejectItem(null);
          setRejectionNotes("");
        },
        onError: (err) => toast.error(`Failed to reject: ${err.message}`),
      },
    );
  }

  if (isLoading) {
    return (
      <div className="rounded-md border border-border">
        <Table>
          <TableHeader>
            <TableRow>
              {[1, 2, 3, 4, 5, 6].map((i) => (
                <TableHead key={i}>
                  <Skeleton className="h-4 w-20" />
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {[1, 2, 3].map((rowIdx) => (
              <TableRow key={rowIdx}>
                {[1, 2, 3, 4, 5, 6].map((colIdx) => (
                  <TableCell key={colIdx}>
                    <Skeleton className="h-4 w-full" />
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <div className="bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-8 text-center">
        <FileText className="size-8 text-muted-foreground/40 mx-auto mb-2" />
        <p className="text-muted-foreground text-[14px]">
          No annotations pending review.
        </p>
      </div>
    );
  }

  return (
    <>
      <div className="rounded-md border border-border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">
                Episode
              </TableHead>
              <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">
                Task
              </TableHead>
              <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">
                Annotator
              </TableHead>
              <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">
                Submitted
              </TableHead>
              <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">
                Segments
              </TableHead>
              <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em] text-right">
                Actions
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((item) => (
              <TableRow
                key={item.assignment_id}
                className="cursor-pointer"
                onClick={() => onReview(item)}
              >
                <TableCell className="font-mono text-[13px]">
                  #{item.episode_index}
                </TableCell>
                <TableCell className="text-[14px]">
                  {item.task_name}
                </TableCell>
                <TableCell className="text-[14px]">
                  {item.annotator_name}
                </TableCell>
                <TableCell className="text-[13px] text-muted-foreground">
                  {item.submitted_at
                    ? new Date(item.submitted_at).toLocaleDateString()
                    : ""}
                </TableCell>
                <TableCell className="font-mono text-[13px]">
                  {item.segments_count}
                </TableCell>
                <TableCell className="text-right">
                  <div
                    className="flex items-center justify-end gap-1"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-success hover:text-success hover:bg-success-soft"
                      disabled={updateAssignment.isPending}
                      onClick={() => handleApprove(item)}
                    >
                      <CheckCircle className="size-4 mr-1" />
                      Approve
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-destructive hover:text-destructive hover:bg-destructive-soft"
                      disabled={updateAssignment.isPending}
                      onClick={() => {
                        setRejectItem(item);
                        setRejectionNotes("");
                      }}
                    >
                      <XCircle className="size-4 mr-1" />
                      Reject
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      {/* Rejection notes dialog */}
      <Dialog
        open={rejectItem !== null}
        onOpenChange={(open) => {
          if (!open) {
            setRejectItem(null);
            setRejectionNotes("");
          }
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Reject Annotation</DialogTitle>
            <DialogDescription>
              Provide feedback for the annotator. Episode #{rejectItem?.episode_index} will be returned to their queue.
            </DialogDescription>
          </DialogHeader>

          <Textarea
            placeholder="Explain what needs to be corrected..."
            value={rejectionNotes}
            onChange={(e) => setRejectionNotes(e.target.value)}
            className="min-h-[100px] text-[13px]"
          />

          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setRejectItem(null);
                setRejectionNotes("");
              }}
            >
              Cancel
            </Button>
            <Button
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              disabled={updateAssignment.isPending}
              onClick={handleRejectSubmit}
            >
              Reject
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
