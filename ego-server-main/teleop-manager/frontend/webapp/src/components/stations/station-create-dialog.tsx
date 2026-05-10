import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { useCreateStation } from "@/lib/api/stations";
import type { StationType } from "@/lib/types";
import { toast } from "sonner";
import { ApiError } from "@/lib/api-client";

interface StationCreateDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function StationCreateDialog({ open, onOpenChange }: StationCreateDialogProps) {
  const createMutation = useCreateStation();
  const [name, setName] = useState("");
  const [stationType, setStationType] = useState<StationType>("single_arm");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);

  function resetForm() {
    setName("");
    setStationType("single_arm");
    setDescription("");
    setError(null);
  }

  function handleClose(nextOpen: boolean) {
    if (!nextOpen) resetForm();
    onOpenChange(nextOpen);
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) {
      setError("Station name is required.");
      return;
    }

    setError(null);
    createMutation.mutate(
      {
        name: name.trim(),
        station_type: stationType,
        ...(description.trim() ? { description: description.trim() } : {}),
      },
      {
        onSuccess: () => {
          toast.success("Station created");
          handleClose(false);
        },
        onError: (err) => {
          if (err instanceof ApiError) {
            setError(err.message);
          } else {
            setError("Failed to create station. Please try again.");
          }
        },
      }
    );
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create Station</DialogTitle>
          <DialogDescription>
            Pre-register a station. It will appear as offline until the physical
            station connects and registers.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="station-name">Name</Label>
            <Input
              id="station-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Station A1"
              autoFocus
            />
          </div>

          <div className="space-y-2">
            <Label>Type</Label>
            <Select
              value={stationType}
              onValueChange={(v) => setStationType(v as StationType)}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="single_arm">Single Arm</SelectItem>
                <SelectItem value="bimanual">Bimanual</SelectItem>
                <SelectItem value="teleop">Teleop</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            <Label htmlFor="station-description">Description (optional)</Label>
            <Textarea
              id="station-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Location, purpose, notes..."
              rows={3}
            />
          </div>

          {error && (
            <p className="text-sm text-destructive">{error}</p>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => handleClose(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="highlight"
              disabled={createMutation.isPending}
            >
              {createMutation.isPending ? "Creating..." : "Create Station"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
