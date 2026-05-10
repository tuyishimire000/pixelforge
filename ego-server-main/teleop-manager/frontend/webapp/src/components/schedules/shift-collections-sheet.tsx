import { useState } from "react";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { useCollections } from "@/lib/api/collections";
import { useSetAssignmentCollections } from "@/lib/api/schedules";
import type { ShiftAssignment, Collection } from "@/lib/types";
import { SHIFT_LABELS } from "@/lib/types";
import { toast } from "sonner";

interface ShiftCollectionsSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  assignment: ShiftAssignment | null;
}

export function ShiftCollectionsSheet({
  open,
  onOpenChange,
  assignment,
}: ShiftCollectionsSheetProps) {
  const { data: collections, isLoading } = useCollections();
  const setCollections = useSetAssignmentCollections();

  const currentIds = new Set((assignment?.collections ?? []).map((c) => c.collection_id));
  const [selected, setSelected] = useState<Set<string>>(currentIds);

  // Reset selection when assignment changes
  const lastId = assignment?.id;
  const [trackedId, setTrackedId] = useState(lastId);
  if (lastId !== trackedId) {
    setTrackedId(lastId);
    setSelected(new Set((assignment?.collections ?? []).map((c) => c.collection_id)));
  }

  const activeCollections = (collections ?? []).filter(
    (c: Collection) => !c.is_archived && c.status !== "cancelled",
  );

  function handleSave() {
    if (!assignment) return;
    setCollections.mutate(
      { assignmentId: assignment.id, collectionIds: [...selected] },
      {
        onSuccess: () => {
          toast.success("Collections updated");
          onOpenChange(false);
        },
        onError: () => toast.error("Failed to update collections"),
      },
    );
  }

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (!assignment) return null;

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent>
        <SheetHeader>
          <SheetTitle className="text-base">
            Shift Collections
          </SheetTitle>
          <p className="text-[12px] text-muted-foreground">
            {assignment.operator_name} - {SHIFT_LABELS[assignment.shift_type].label},{" "}
            {new Date(assignment.date + "T00:00:00").toLocaleDateString()}
          </p>
        </SheetHeader>

        <div className="mt-4 space-y-2 max-h-[60vh] overflow-y-auto">
          {isLoading ? (
            [1, 2, 3].map((i) => <Skeleton key={i} className="h-10" />)
          ) : activeCollections.length === 0 ? (
            <p className="text-[12px] text-muted-foreground text-center py-4">No collections</p>
          ) : (
            activeCollections.map((c: Collection) => (
              <label
                key={c.id}
                className="flex items-center gap-2 p-2 rounded-md hover:bg-muted/50 cursor-pointer"
              >
                <Checkbox
                  checked={selected.has(c.id)}
                  onCheckedChange={() => toggle(c.id)}
                />
                <div className="flex-1 min-w-0">
                  <span className="text-[13px] truncate block">{c.name ?? c.id.slice(0, 8)}</span>
                </div>
                <Badge variant="pill" className="text-[9px]">{c.status}</Badge>
              </label>
            ))
          )}
        </div>

        <div className="mt-4 flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="highlight"
            size="sm"
            disabled={setCollections.isPending}
            onClick={handleSave}
          >
            Save
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
