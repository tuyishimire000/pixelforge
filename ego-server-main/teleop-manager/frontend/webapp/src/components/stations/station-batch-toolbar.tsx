import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useApproveStation } from "@/lib/api/stations";
import type { Station } from "@/lib/types";
import { CheckCircle, XCircle, Loader2 } from "lucide-react";
import { toast } from "sonner";

interface StationBatchToolbarProps {
  selectedItems: Station[];
  onComplete: () => void;
}

export function StationBatchToolbar({
  selectedItems,
  onComplete,
}: StationBatchToolbarProps) {
  const approveStation = useApproveStation();
  const [isProcessing, setIsProcessing] = useState(false);

  const approvable = selectedItems.filter((s) => s.approval_status === "pending");
  const rejectable = selectedItems.filter((s) => s.approval_status === "pending");

  async function handleBulkAction(items: Station[], status: "approved" | "rejected") {
    setIsProcessing(true);
    const results = await Promise.allSettled(
      items.map((s) =>
        approveStation.mutateAsync({ id: s.id, approval_status: status })
      )
    );
    const succeeded = results.filter((r) => r.status === "fulfilled").length;
    const failed = results.filter((r) => r.status === "rejected").length;

    if (failed === 0) {
      toast.success(`${succeeded} station${succeeded !== 1 ? "s" : ""} ${status}`);
    } else {
      toast.error(`${succeeded} succeeded, ${failed} failed`);
    }
    setIsProcessing(false);
    onComplete();
  }

  if (selectedItems.length === 0) return null;

  return (
    <div className="flex items-center gap-3 rounded-lg border border-border bg-surface/50 px-4 py-2">
      <span className="text-sm text-muted-foreground">
        {selectedItems.length} selected
      </span>

      {isProcessing && (
        <span className="flex items-center gap-1.5 text-sm text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" />
          Processing...
        </span>
      )}

      <div className="ml-auto flex items-center gap-2">
        {rejectable.length > 0 && (
          <Button
            variant="destructive"
            size="sm"
            onClick={() => handleBulkAction(rejectable, "rejected")}
            disabled={isProcessing}
          >
            <XCircle className="size-3.5" />
            Reject {rejectable.length}
          </Button>
        )}
        {approvable.length > 0 && (
          <Button
            variant="highlight"
            size="sm"
            onClick={() => handleBulkAction(approvable, "approved")}
            disabled={isProcessing}
          >
            <CheckCircle className="size-3.5" />
            Approve {approvable.length}
          </Button>
        )}
      </div>
    </div>
  );
}
