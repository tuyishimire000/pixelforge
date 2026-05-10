import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import * as Popover from "@radix-ui/react-popover";
import { Check, ChevronDown, Search, X } from "lucide-react";
import type { User } from "@/lib/types";
import { useAssignOperators, useUsers } from "@/lib/api/collections";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

interface OperatorDropdownProps {
  collectionId: string;
  assignedOperatorIds: string[];
  userNameMap: Map<string, string>;
  disabled?: boolean;
}

export function OperatorDropdown({
  collectionId,
  assignedOperatorIds,
  userNameMap,
  disabled,
}: OperatorDropdownProps) {
  const { data: users } = useUsers();
  const assignOperators = useAssignOperators();
  const [selected, setSelected] = useState<Set<string>>(new Set(assignedOperatorIds));
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const activeOperators = (users ?? []).filter(
    (u: User) => u.is_active && (u.role === "operator" || u.role === "manager"),
  );

  const filtered = query.trim()
    ? activeOperators.filter((u) =>
        u.display_name.toLowerCase().includes(query.toLowerCase()),
      )
    : activeOperators;

  // Sort: selected first, then alphabetical
  const sorted = [...filtered].sort((a, b) => {
    const aSelected = selected.has(a.id) ? 0 : 1;
    const bSelected = selected.has(b.id) ? 0 : 1;
    if (aSelected !== bSelected) return aSelected - bSelected;
    return a.display_name.localeCompare(b.display_name);
  });

  // Sync selection state when prop changes (e.g. after mutation invalidation)
  useEffect(() => {
    if (!open) {
      setSelected(new Set(assignedOperatorIds));
    }
  }, [assignedOperatorIds, open]);

  const handleOpenChange = (nextOpen: boolean) => {
    if (nextOpen) {
      setSelected(new Set(assignedOperatorIds));
      setQuery("");
    } else {
      // Save on close if changed
      const currentSet = new Set(assignedOperatorIds);
      const changed =
        selected.size !== currentSet.size ||
        [...selected].some((id) => !currentSet.has(id));
      if (changed) {
        assignOperators.mutate(
          { collectionId, operatorIds: Array.from(selected) },
          {
            onError: (err) =>
              toast.error(
                err instanceof Error ? err.message : "Failed to update operators",
              ),
          },
        );
      }
    }
    setOpen(nextOpen);
  };

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const label =
    assignedOperatorIds.length === 0
      ? "Unassigned"
      : assignedOperatorIds.length === 1
        ? (userNameMap.get(assignedOperatorIds[0]!) ?? assignedOperatorIds[0]!.slice(0, 8))
        : `${assignedOperatorIds.length} people`;

  if (disabled) {
    return (
      <Badge
        variant="chip"
        className={cn(
          assignedOperatorIds.length > 0
            ? "bg-highlight-soft text-highlight"
            : "bg-surface text-muted-foreground",
        )}
      >
        {label}
      </Badge>
    );
  }

  return (
    <Popover.Root open={open} onOpenChange={handleOpenChange}>
      <Popover.Trigger asChild>
        <button
          className="inline-flex items-center gap-1 outline-none"
          onClick={(e) => e.stopPropagation()}
        >
          <Badge
            variant="chip"
            className={cn(
              "cursor-pointer",
              assignedOperatorIds.length > 0
                ? "bg-highlight-soft text-highlight"
                : "bg-surface text-muted-foreground",
            )}
          >
            {label}
            <ChevronDown className="ml-0.5 size-3 opacity-60" />
          </Badge>
        </button>
      </Popover.Trigger>

      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={4}
          className="z-50 min-w-[8rem] w-[240px] overflow-hidden bg-popover backdrop-blur-[var(--glass-blur)] border border-border rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12)] text-popover-foreground animate-in fade-in-0 zoom-in-95 outline-none"
          onClick={(e) => e.stopPropagation()}
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            inputRef.current?.focus();
          }}
        >
          {/* Search */}
          <div className="flex items-center gap-2 px-2.5 py-2 border-b border-border">
            <Search className="size-3.5 text-muted-foreground shrink-0" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search people..."
              className="flex-1 bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
            />
            {query && (
              <button
                onClick={() => setQuery("")}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="size-3" />
              </button>
            )}
          </div>

          {/* List */}
          <div className="max-h-[240px] overflow-y-auto p-1">
            {sorted.length === 0 ? (
              <p className="text-[13px] text-muted-foreground py-6 text-center">
                {query ? "No matching people" : "No active people"}
              </p>
            ) : (
              sorted.map((u: User) => {
                const isSelected = selected.has(u.id);
                return (
                  <button
                    key={u.id}
                    type="button"
                    onClick={() => toggle(u.id)}
                    className={cn(
                      "relative flex cursor-default select-none items-center w-full rounded-lg py-[7px] pl-8 pr-2.5 text-[13px] text-left transition-colors",
                      isSelected ? "bg-hover" : "hover:bg-hover",
                    )}
                  >
                    <span className="absolute left-2.5 flex size-3.5 items-center justify-center">
                      {isSelected && <Check className="size-4 text-highlight" />}
                    </span>
                    <span className="truncate">{u.display_name}</span>
                  </button>
                );
              })
            )}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
