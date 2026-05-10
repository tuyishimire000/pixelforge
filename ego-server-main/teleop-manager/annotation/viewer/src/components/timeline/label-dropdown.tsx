// Vocabulary-constrained label selector for timeline segments.
// Uses Radix Select with color swatches and optional grouping.

import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Input } from "@/components/ui/input";
import type { VocabularyLabel } from "@/lib/types";

export interface LabelDropdownProps {
  labels: VocabularyLabel[];
  value: string;
  onChange: (labelId: string, labelText: string) => void;
}

export function LabelDropdown({ labels, value, onChange }: LabelDropdownProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");

  // Group labels by their group field (null group = ungrouped)
  const grouped = useMemo(() => {
    const groups = new Map<string | null, VocabularyLabel[]>();
    for (const label of labels) {
      const key = label.group ?? null;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(label);
    }
    return groups;
  }, [labels]);

  const filteredGroups = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [...grouped.entries()];

    return [...grouped.entries()]
      .map(([group, groupLabels]) => [
        group,
        groupLabels.filter((label) => label.name.toLowerCase().includes(q)),
      ] as const)
      .filter(([, groupLabels]) => groupLabels.length > 0);
  }, [grouped, query]);

  const handleChange = (labelId: string) => {
    const label = labels.find((l) => l.id === labelId);
    if (label) {
      onChange(label.id, label.name);
      setQuery("");
    }
  };

  return (
    <Select
      value={value}
      onValueChange={handleChange}
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen);
        if (!nextOpen) setQuery("");
      }}
    >
      <SelectTrigger className="h-8 w-full min-w-0 text-[12px]">
        <SelectValue className="min-w-0 truncate" placeholder="Select label..." />
      </SelectTrigger>
      <SelectContent>
        <div className="border-b border-border p-1">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.stopPropagation()}
              placeholder="Search labels..."
              className="h-8 pl-7 text-[12px]"
            />
          </div>
        </div>

        {filteredGroups.length === 0 && (
          <div className="px-2 py-2 text-[12px] text-muted-foreground">
            No labels found
          </div>
        )}

        {filteredGroups.map(([group, groupLabels]) => (
          <SelectGroup key={group ?? "__ungrouped"}>
            {group && <SelectLabel>{group}</SelectLabel>}
            {groupLabels.map((label) => (
              <SelectItem key={label.id} value={label.id}>
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    className="size-2.5 rounded-full shrink-0"
                    style={{ backgroundColor: label.color ?? "#bab0ac" }}
                  />
                  <span className="min-w-0 flex-1 truncate text-[12px]">{label.name}</span>
                </span>
              </SelectItem>
            ))}
          </SelectGroup>
        ))}
      </SelectContent>
    </Select>
  );
}
