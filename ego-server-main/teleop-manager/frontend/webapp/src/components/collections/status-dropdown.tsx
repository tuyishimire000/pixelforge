import { cn } from "@/lib/utils";
import type { CollectionStatus } from "@/lib/types";
import { COLLECTION_TRANSITIONS } from "@/lib/types";
import { useUpdateCollection } from "@/lib/api/collections";
import { Badge } from "@/components/ui/badge";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ChevronDown } from "lucide-react";

const STATUS_STYLES: Record<CollectionStatus, string> = {
  draft: "bg-muted text-muted-foreground",
  assigned: "bg-info-soft text-info",
  in_progress: "bg-highlight-soft text-highlight",
  paused: "bg-warning-soft text-warning",
  completed: "bg-success-soft text-success",
  cancelled: "bg-destructive-soft text-destructive",
};

const STATUS_LABELS: Record<CollectionStatus, string> = {
  draft: "Draft",
  assigned: "Assigned",
  in_progress: "In Progress",
  paused: "Paused",
  completed: "Completed",
  cancelled: "Cancelled",
};

interface StatusDropdownProps {
  collectionId: string;
  status: CollectionStatus;
  disabled?: boolean;
}

export function StatusDropdown({ collectionId, status, disabled }: StatusDropdownProps) {
  const updateCollection = useUpdateCollection();
  const validNextStates = COLLECTION_TRANSITIONS[status];

  // Terminal states or disabled -- render static badge
  if (validNextStates.length === 0 || disabled) {
    return (
      <Badge variant="chip" className={cn(STATUS_STYLES[status])}>
        {STATUS_LABELS[status]}
      </Badge>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          className="inline-flex items-center gap-1 outline-none"
          onClick={(e) => e.stopPropagation()}
        >
          <Badge variant="chip" className={cn(STATUS_STYLES[status], "cursor-pointer")}>
            {STATUS_LABELS[status]}
            <ChevronDown className="ml-0.5 size-3 opacity-60" />
          </Badge>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" onClick={(e) => e.stopPropagation()}>
        {validNextStates.map((nextStatus) => (
          <DropdownMenuItem
            key={nextStatus}
            onClick={() => {
              updateCollection.mutate({ id: collectionId, status: nextStatus });
            }}
          >
            <span
              className={cn(
                "mr-2 inline-block size-2 rounded-full",
                STATUS_STYLES[nextStatus].split(" ")[0]
              )}
            />
            {STATUS_LABELS[nextStatus]}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export { STATUS_LABELS, STATUS_STYLES };
