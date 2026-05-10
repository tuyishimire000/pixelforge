import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useUpdateUser } from "@/lib/api/users";
import type { User } from "@/lib/types";
import { CheckCircle, XCircle, Loader2 } from "lucide-react";
import { toast } from "sonner";

interface UserBatchToolbarProps {
  selectedItems: User[];
  onComplete: () => void;
}

export function UserBatchToolbar({
  selectedItems,
  onComplete,
}: UserBatchToolbarProps) {
  const updateUser = useUpdateUser();
  const [isProcessing, setIsProcessing] = useState(false);

  const approvable = selectedItems.filter((u) => u.approval_status === "pending");
  const rejectable = selectedItems.filter((u) => u.approval_status === "pending");

  async function handleBulkAction(items: User[], status: "approved" | "rejected") {
    setIsProcessing(true);
    const results = await Promise.allSettled(
      items.map((u) =>
        updateUser.mutateAsync({ id: u.id, payload: { approval_status: status } })
      )
    );
    const succeeded = results.filter((r) => r.status === "fulfilled").length;
    const failed = results.filter((r) => r.status === "rejected").length;

    if (failed === 0) {
      toast.success(`${succeeded} user${succeeded !== 1 ? "s" : ""} ${status}`);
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
