import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Search, X } from "lucide-react";
import { useUsers } from "@/lib/api/collections";
import { getSchedulableUsers } from "@/lib/schedule-utils";
import type { User } from "@/lib/types";

interface PlanOperatorSelectorProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  currentOperatorIds: string[];
  onSave: (operatorIds: string[]) => void;
}

export function PlanOperatorSelector({
  open,
  onOpenChange,
  currentOperatorIds,
  onSave,
}: PlanOperatorSelectorProps) {
  const { data: users, isLoading } = useUsers();
  const [selected, setSelected] = useState<Set<string>>(new Set(currentOperatorIds));
  const [search, setSearch] = useState("");

  // Reset selection when dialog opens with new data
  const [trackedIds, setTrackedIds] = useState(currentOperatorIds);
  if (JSON.stringify(currentOperatorIds) !== JSON.stringify(trackedIds)) {
    setTrackedIds(currentOperatorIds);
    setSelected(new Set(currentOperatorIds));
  }

  const operators = getSchedulableUsers(users ?? []);

  const filtered = search
    ? operators.filter((u) =>
        u.display_name.toLowerCase().includes(search.toLowerCase()) ||
        u.email.toLowerCase().includes(search.toLowerCase()),
      )
    : operators;

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function handleSave() {
    onSave([...selected]);
    onOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle className="text-base">Assign Operators</DialogTitle>
        </DialogHeader>

        <div className="relative">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <Input
            className="pl-7 pr-7 h-8 text-[13px]"
            placeholder="Search operators..."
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

        <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
          <button className="hover:text-foreground" onClick={() => setSelected(new Set(operators.map((o) => o.id)))}>
            All
          </button>
          <span>/</span>
          <button className="hover:text-foreground" onClick={() => setSelected(new Set())}>
            None
          </button>
          <span className="ml-auto">{selected.size} selected</span>
        </div>

        <div className="space-y-1 max-h-[300px] overflow-y-auto">
          {isLoading ? (
            [1, 2, 3].map((i) => <Skeleton key={i} className="h-8" />)
          ) : filtered.length === 0 ? (
            <p className="text-[12px] text-muted-foreground text-center py-4">No operators found</p>
          ) : (
            filtered.map((u: User) => (
              <label
                key={u.id}
                className="flex items-center gap-2 p-2 rounded-md hover:bg-muted/50 cursor-pointer"
              >
                <Checkbox
                  checked={selected.has(u.id)}
                  onCheckedChange={() => toggle(u.id)}
                />
                <span className="text-[13px]">{u.display_name}</span>
              </label>
            ))
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="highlight" size="sm" onClick={handleSave}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
