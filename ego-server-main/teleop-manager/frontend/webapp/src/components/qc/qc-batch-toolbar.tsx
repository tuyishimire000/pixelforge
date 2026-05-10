// Batch toolbar for QC review: approve/reject multiple items.

import { Button } from "@/components/ui/button";
import { useBatchUpdateQc } from "@/lib/api/qc";
import type { QcResult, QcStatus } from "@/lib/types";
import { QC_TRANSITIONS } from "@/lib/types";
import { CheckCircle, XCircle, Loader2 } from "lucide-react";

interface QcBatchToolbarProps {
  selectedItems: QcResult[];
  onComplete: () => void;
}

function getApproveTarget(status: QcStatus): QcStatus | null {
  if (QC_TRANSITIONS[status]?.includes("approved")) return "approved";
  return null;
}

function getRejectTarget(status: QcStatus): QcStatus | null {
  if (QC_TRANSITIONS[status]?.includes("rejected")) return "rejected";
  return null;
}

export function QcBatchToolbar({
  selectedItems,
  onComplete,
}: QcBatchToolbarProps) {
  const batchUpdate = useBatchUpdateQc();

  const approvable = selectedItems.filter(
    (item) => getApproveTarget(item.status) !== null
  );
  const rejectable = selectedItems.filter(
    (item) => getRejectTarget(item.status) !== null
  );

  function handleBatchApprove() {
    const items = approvable.map((item) => ({
      id: item.id,
      status: getApproveTarget(item.status)!,
    }));
    batchUpdate.mutate(items, { onSuccess: onComplete });
  }

  function handleBatchReject() {
    const items = rejectable.map((item) => ({
      id: item.id,
      status: getRejectTarget(item.status)!,
    }));
    batchUpdate.mutate(items, { onSuccess: onComplete });
  }

  if (selectedItems.length === 0) return null;

  return (
    <div className="flex items-center gap-3 rounded-lg border border-border bg-surface/50 px-4 py-2">
      <span className="text-sm text-muted-foreground">
        {selectedItems.length} selected
      </span>

      {batchUpdate.isPending && (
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
            onClick={handleBatchReject}
            disabled={batchUpdate.isPending}
          >
            <XCircle className="size-3.5" />
            Reject {rejectable.length}
          </Button>
        )}
        {approvable.length > 0 && (
          <Button
            variant="highlight"
            size="sm"
            onClick={handleBatchApprove}
            disabled={batchUpdate.isPending}
          >
            <CheckCircle className="size-3.5" />
            Approve {approvable.length}
          </Button>
        )}
      </div>
    </div>
  );
}
