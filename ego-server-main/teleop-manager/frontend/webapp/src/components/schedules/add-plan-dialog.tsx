import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Search, X } from "lucide-react";
import { useCollections } from "@/lib/api/collections";
import type { Collection, ShiftType } from "@/lib/types";

interface AddPlanDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  date: string;
  shiftType: ShiftType;
  existingCollectionIds: string[];
  onAdd: (collectionId: string, targetEpisodes: number) => void;
}

export function AddPlanDialog({
  open,
  onOpenChange,
  date,
  shiftType,
  existingCollectionIds,
  onAdd,
}: AddPlanDialogProps) {
  const { data: collections, isLoading } = useCollections();
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [target, setTarget] = useState("");

  const activeCollections = (collections ?? []).filter(
    (c: Collection) => !c.is_archived && c.status !== "cancelled",
  );

  const existingSet = new Set(existingCollectionIds);
  const filtered = activeCollections.filter((c: Collection) => {
    if (existingSet.has(c.id)) return false;
    if (!search) return true;
    return (
      (c.name ?? "").toLowerCase().includes(search.toLowerCase()) ||
      c.id.toLowerCase().includes(search.toLowerCase())
    );
  });

  const selectedColl = selectedId
    ? activeCollections.find((c: Collection) => c.id === selectedId)
    : null;

  function handleAdd() {
    if (!selectedId) return;
    const t = parseInt(target, 10);
    onAdd(selectedId, isNaN(t) || t < 0 ? 0 : t);
    setSelectedId(null);
    setTarget("");
    setSearch("");
    onOpenChange(false);
  }

  function handleSelect(id: string) {
    setSelectedId(id);
    const coll = activeCollections.find((c: Collection) => c.id === id);
    if (coll?.target_episodes) {
      setTarget(String(coll.target_episodes));
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="text-base">Add Task to Shift</DialogTitle>
        </DialogHeader>

        {!selectedId ? (
          <>
            <div className="relative">
              <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
              <Input
                className="pl-7 pr-7 h-8 text-[13px]"
                placeholder="Search collections..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              {search && (
                <button
                  className="absolute right-2 top-1/2 -translate-y-1/2"
                  onClick={() => setSearch("")}
                >
                  <X className="size-3.5 text-muted-foreground" />
                </button>
              )}
            </div>

            <div className="space-y-1 max-h-[300px] overflow-y-auto">
              {isLoading ? (
                [1, 2, 3].map((i) => <Skeleton key={i} className="h-8" />)
              ) : filtered.length === 0 ? (
                <p className="text-[12px] text-muted-foreground text-center py-4">
                  {existingCollectionIds.length > 0 && activeCollections.length === existingCollectionIds.length
                    ? "All collections already added"
                    : "No collections found"}
                </p>
              ) : (
                filtered.map((c: Collection) => (
                  <Button
                    key={c.id}
                    variant="ghost"
                    size="sm"
                    className="w-full justify-start text-[13px]"
                    onClick={() => handleSelect(c.id)}
                  >
                    <span className="truncate">{c.name ?? c.id.slice(0, 8)}</span>
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {c.completed_episodes}/{c.target_episodes} ep
                    </span>
                  </Button>
                ))
              )}
            </div>
          </>
        ) : (
          <div className="space-y-4">
            <div>
              <div className="text-[13px] font-medium">
                {selectedColl?.name ?? selectedId.slice(0, 8)}
              </div>
              <button
                className="text-[11px] text-muted-foreground hover:underline"
                onClick={() => setSelectedId(null)}
              >
                Change selection
              </button>
            </div>
            <div>
              <label className="text-[12px] font-medium text-muted-foreground block mb-1">
                Episode Target for This Shift
              </label>
              <Input
                type="number"
                min={0}
                className="h-8 text-[13px] w-32"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                placeholder="0"
              />
            </div>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button variant="highlight" size="sm" onClick={handleAdd}>
                Add Task
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
