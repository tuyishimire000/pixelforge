import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Loader2 } from "lucide-react";
import { useTasks } from "@/lib/api/tasks";
import { useReassignEpisode } from "@/lib/api/episodes";
import { toast } from "sonner";

interface ReassignEpisodeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  episodeId: string;
  currentTaskId: string;
  onSuccess?: () => void;
}

export function ReassignEpisodeDialog({
  open,
  onOpenChange,
  episodeId,
  currentTaskId,
  onSuccess,
}: ReassignEpisodeDialogProps) {
  const [targetTaskId, setTargetTaskId] = useState<string | null>(null);
  const { data: tasks } = useTasks();
  const reassign = useReassignEpisode();

  const availableTasks = (tasks ?? []).filter(
    (t) => t.id !== currentTaskId && !t.is_archived,
  );

  function handleSubmit() {
    if (!targetTaskId) return;

    reassign.mutate(
      { episodeId, targetTaskId },
      {
        onSuccess: () => {
          toast.success("Episode reassigned");
          onOpenChange(false);
          setTargetTaskId(null);
          onSuccess?.();
        },
        onError: (err) => {
          toast.error(`Reassign failed: ${err.message}`);
        },
      },
    );
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        if (!v) setTargetTaskId(null);
        onOpenChange(v);
      }}
    >
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle>Reassign Episode</DialogTitle>
          <DialogDescription>
            Move this episode to a different task. The recording data stays in
            place — only the task assignment changes.
          </DialogDescription>
        </DialogHeader>

        <Select
          value={targetTaskId ?? undefined}
          onValueChange={setTargetTaskId}
        >
          <SelectTrigger>
            <SelectValue placeholder="Select target task..." />
          </SelectTrigger>
          <SelectContent>
            {availableTasks.map((t) => (
              <SelectItem key={t.id} value={t.id}>
                {t.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <div className="flex justify-end gap-2 pt-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => onOpenChange(false)}
            disabled={reassign.isPending}
          >
            Cancel
          </Button>
          <Button
            size="sm"
            onClick={handleSubmit}
            disabled={!targetTaskId || reassign.isPending}
          >
            {reassign.isPending && (
              <Loader2 className="size-3.5 animate-spin mr-1" />
            )}
            Reassign
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
