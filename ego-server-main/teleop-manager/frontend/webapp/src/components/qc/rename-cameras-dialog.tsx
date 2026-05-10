import { useState, useEffect } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ArrowRight, Loader2 } from "lucide-react";
import { useRenameCameras } from "@/lib/api/qc";
import { toast } from "sonner";

interface RenameCamerasDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  cameraNames: string[];
  episodeId: string;
  qcId: string;
}

const VALID_NAME = /^[a-z][a-z0-9_]*$/;

export function RenameCamerasDialog({
  open,
  onOpenChange,
  cameraNames,
  episodeId,
  qcId,
}: RenameCamerasDialogProps) {
  const [names, setNames] = useState<Record<string, string>>({});
  const rename = useRenameCameras();

  // Reset form when dialog opens or camera names change
  useEffect(() => {
    if (open) {
      setNames(Object.fromEntries(cameraNames.map((n) => [n, n])));
    }
  }, [open, cameraNames]);

  const newValues = Object.values(names);
  const hasDuplicates = new Set(newValues).size !== newValues.length;
  const hasInvalid = newValues.some((v) => !VALID_NAME.test(v));
  const hasChanges = cameraNames.some((n) => names[n] !== n);
  const canSubmit = hasChanges && !hasDuplicates && !hasInvalid && !rename.isPending;

  function handleSubmit() {
    const mappings: Record<string, string> = {};
    for (const old of cameraNames) {
      const newName = names[old];
      if (newName && newName !== old) {
        mappings[old] = newName;
      }
    }
    if (Object.keys(mappings).length === 0) return;

    rename.mutate(
      { episodeId, qcId, mappings },
      {
        onSuccess: () => {
          toast.success("Camera names updated");
          onOpenChange(false);
        },
        onError: (err) => {
          toast.error(`Rename failed: ${err.message}`);
        },
      },
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle>Rename Cameras</DialogTitle>
        </DialogHeader>

        <div className="space-y-3">
          {cameraNames.map((oldName) => {
            const newName = names[oldName] ?? oldName;
            const isChanged = newName !== oldName;
            const isDuplicate =
              newValues.filter((v) => v === newName).length > 1;
            const isInvalid = newName.length > 0 && !VALID_NAME.test(newName);

            return (
              <div key={oldName} className="flex items-center gap-2">
                <span className="text-sm font-mono text-muted-foreground w-28 truncate shrink-0">
                  {oldName}
                </span>
                <ArrowRight className="size-3.5 text-muted-foreground shrink-0" />
                <Input
                  value={newName}
                  onChange={(e) =>
                    setNames((prev) => ({
                      ...prev,
                      [oldName]: e.target.value.toLowerCase(),
                    }))
                  }
                  className={
                    isDuplicate || isInvalid
                      ? "border-destructive text-destructive"
                      : isChanged
                        ? "border-primary"
                        : ""
                  }
                  placeholder={oldName}
                />
              </div>
            );
          })}

          {hasInvalid && (
            <p className="text-xs text-destructive">
              Names must start with a letter and contain only lowercase letters,
              numbers, and underscores.
            </p>
          )}
          {hasDuplicates && (
            <p className="text-xs text-destructive">
              Camera names must be unique.
            </p>
          )}
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => onOpenChange(false)}
            disabled={rename.isPending}
          >
            Cancel
          </Button>
          <Button
            size="sm"
            onClick={handleSubmit}
            disabled={!canSubmit}
          >
            {rename.isPending && (
              <Loader2 className="size-3.5 animate-spin mr-1" />
            )}
            Rename
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
