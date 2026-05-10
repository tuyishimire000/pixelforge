// Vocabulary editor form component for creating/editing vocabularies.
// Manages groups and labels with auto-assigned colors and reordering.

import { useState, useCallback } from "react";
import { ChevronUp, ChevronDown, Trash2, Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { VocabularyLabel, VocabularyGroup } from "@/lib/types";

// Tableau 10 color palette (16 colors)
const TABLEAU_PALETTE = [
  "#4e79a7", "#f28e2b", "#e15759", "#76b7b2",
  "#59a14f", "#edc948", "#b07aa1", "#ff9da7",
  "#9c755f", "#bab0ac", "#af7aa1", "#86bcb6",
  "#d37295", "#8cd17d", "#b6992d", "#499894",
];

function nextColor(existingLabels: VocabularyLabel[]): string {
  const usedColors = new Set(existingLabels.map((l) => l.color?.toLowerCase()));
  for (const c of TABLEAU_PALETTE) {
    if (!usedColors.has(c.toLowerCase())) return c;
  }
  // All colors used -- cycle from the beginning
  return TABLEAU_PALETTE[existingLabels.length % TABLEAU_PALETTE.length];
}

function generateId(): string {
  return crypto.randomUUID();
}

// ---- Color Picker (inline 4x4 grid) ----

interface ColorPickerProps {
  value: string | null;
  onChange: (color: string) => void;
}

function ColorPicker({ value, onChange }: ColorPickerProps) {
  const [open, setOpen] = useState(false);

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="w-5 h-5 rounded-full border border-border shrink-0 transition-shadow hover:ring-2 hover:ring-highlight/25"
        style={{ backgroundColor: value || "#bab0ac" }}
        aria-label="Pick color"
      />
      {open && (
        <div className="absolute top-7 left-0 z-50 bg-popover backdrop-blur-[var(--glass-blur)] border border-border rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12)] p-2">
          <div className="grid grid-cols-4 gap-1.5">
            {TABLEAU_PALETTE.map((color) => (
              <button
                key={color}
                type="button"
                onClick={() => {
                  onChange(color);
                  setOpen(false);
                }}
                className={`w-5 h-5 rounded-full border transition-shadow ${
                  value?.toLowerCase() === color.toLowerCase()
                    ? "border-highlight ring-2 ring-highlight/25"
                    : "border-border hover:ring-2 hover:ring-highlight/25"
                }`}
                style={{ backgroundColor: color }}
                aria-label={`Color ${color}`}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ---- Main Editor ----

export interface VocabularyEditorProps {
  initialData?: {
    name: string;
    description: string | null;
    labels: VocabularyLabel[];
    groups: VocabularyGroup[];
  };
  onSave: (data: {
    name: string;
    description: string | null;
    labels: VocabularyLabel[];
    groups: VocabularyGroup[];
  }) => void;
  onCancel: () => void;
  isLoading?: boolean;
}

export function VocabularyEditor({
  initialData,
  onSave,
  onCancel,
  isLoading,
}: VocabularyEditorProps) {
  const [name, setName] = useState(initialData?.name ?? "");
  const [description, setDescription] = useState(initialData?.description ?? "");
  const [groups, setGroups] = useState<VocabularyGroup[]>(
    initialData?.groups ?? [],
  );
  const [labels, setLabels] = useState<VocabularyLabel[]>(
    initialData?.labels ?? [],
  );

  // ---- Group management ----

  const addGroup = useCallback(() => {
    const newOrder = groups.length;
    setGroups((prev) => [
      ...prev,
      { id: generateId(), name: "", order: newOrder },
    ]);
  }, [groups.length]);

  const updateGroup = useCallback((id: string, newName: string) => {
    setGroups((prev) =>
      prev.map((g) => (g.id === id ? { ...g, name: newName } : g)),
    );
  }, []);

  const removeGroup = useCallback(
    (id: string) => {
      const group = groups.find((g) => g.id === id);
      setGroups((prev) => prev.filter((g) => g.id !== id));
      // Ungroup labels that belong to deleted group
      if (group) {
        setLabels((prev) =>
          prev.map((l) =>
            l.group === group.name ? { ...l, group: null } : l,
          ),
        );
      }
    },
    [groups],
  );

  // ---- Label management ----

  const addLabel = useCallback(() => {
    const color = nextColor(labels);
    const newOrder = labels.length;
    setLabels((prev) => [
      ...prev,
      {
        id: generateId(),
        name: "",
        group: null,
        color,
        description: null,
        order: newOrder,
      },
    ]);
  }, [labels]);

  const updateLabel = useCallback(
    (id: string, updates: Partial<VocabularyLabel>) => {
      setLabels((prev) =>
        prev.map((l) => (l.id === id ? { ...l, ...updates } : l)),
      );
    },
    [],
  );

  const removeLabel = useCallback((id: string) => {
    setLabels((prev) => {
      const filtered = prev.filter((l) => l.id !== id);
      // Re-index orders
      return filtered.map((l, i) => ({ ...l, order: i }));
    });
  }, []);

  // ---- Reorder labels within same group ----

  const moveLabel = useCallback(
    (id: string, direction: "up" | "down") => {
      setLabels((prev) => {
        const label = prev.find((l) => l.id === id);
        if (!label) return prev;

        // Get labels in the same group, sorted by order
        const sameGroup = prev
          .filter((l) => l.group === label.group)
          .sort((a, b) => a.order - b.order);
        const idx = sameGroup.findIndex((l) => l.id === id);

        if (direction === "up" && idx <= 0) return prev;
        if (direction === "down" && idx >= sameGroup.length - 1) return prev;

        const swapIdx = direction === "up" ? idx - 1 : idx + 1;
        const swapLabel = sameGroup[swapIdx];

        // Swap orders
        return prev.map((l) => {
          if (l.id === label.id) return { ...l, order: swapLabel.order };
          if (l.id === swapLabel.id) return { ...l, order: label.order };
          return l;
        });
      });
    },
    [],
  );

  // ---- Group labels for display ----

  const groupedLabels = (() => {
    const map = new Map<string, VocabularyLabel[]>();
    // "Ungrouped" first
    map.set("__ungrouped__", []);
    for (const g of groups) {
      map.set(g.name, []);
    }
    for (const l of [...labels].sort((a, b) => a.order - b.order)) {
      const key = l.group ?? "__ungrouped__";
      const arr = map.get(key);
      if (arr) {
        arr.push(l);
      } else {
        // Group was deleted, show under ungrouped
        map.get("__ungrouped__")!.push(l);
      }
    }
    return map;
  })();

  // ---- Submit ----

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    onSave({
      name: name.trim(),
      description: description.trim() || null,
      labels,
      groups,
    });
  }

  const isValid = name.trim().length > 0;

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-6">
      {/* Name + Description */}
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <Label htmlFor="vocab-name" className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            Name
          </Label>
          <Input
            id="vocab-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g., Kitchen Actions"
            className="text-[13px]"
            required
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="vocab-desc" className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            Description
          </Label>
          <Input
            id="vocab-desc"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description"
            className="text-[13px]"
          />
        </div>
      </div>

      {/* Groups */}
      <div className="flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            Groups
          </span>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={addGroup}
          >
            <Plus className="size-3" />
            Add Group
          </Button>
        </div>
        {groups.length === 0 && (
          <p className="text-[13px] text-muted-foreground">No groups defined. Labels will be ungrouped.</p>
        )}
        {groups.map((group) => (
          <div key={group.id} className="flex items-center gap-2">
            <Input
              value={group.name}
              onChange={(e) => updateGroup(group.id, e.target.value)}
              placeholder="Group name"
              className="text-[13px] flex-1"
            />
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={() => removeGroup(group.id)}
              aria-label="Remove group"
            >
              <X className="size-3" />
            </Button>
          </div>
        ))}
      </div>

      {/* Labels */}
      <div className="flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            Labels
          </span>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={addLabel}
          >
            <Plus className="size-3" />
            Add Label
          </Button>
        </div>

        {labels.length === 0 && (
          <p className="text-[13px] text-muted-foreground">No labels yet. Add labels to define your vocabulary.</p>
        )}

        {Array.from(groupedLabels.entries()).map(([groupKey, groupLabels]) => {
          if (groupLabels.length === 0 && groupKey !== "__ungrouped__") return null;
          if (groupLabels.length === 0) return null;
          return (
            <div key={groupKey} className="flex flex-col gap-2">
              {groupKey !== "__ungrouped__" && (
                <span className="text-[11px] font-medium text-muted-foreground mt-1">
                  {groupKey}
                </span>
              )}
              {groupKey === "__ungrouped__" && groups.length > 0 && (
                <span className="text-[11px] font-medium text-muted-foreground mt-1">
                  Ungrouped
                </span>
              )}
              {groupLabels.map((label) => (
                <div
                  key={label.id}
                  className="flex items-center gap-2 bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-lg p-2"
                >
                  {/* Color swatch */}
                  <ColorPicker
                    value={label.color}
                    onChange={(color) =>
                      updateLabel(label.id, { color })
                    }
                  />

                  {/* Order indicator */}
                  <span className="text-[11px] font-mono text-muted-foreground w-5 text-center shrink-0">
                    {label.order + 1}
                  </span>

                  {/* Name */}
                  <Input
                    value={label.name}
                    onChange={(e) =>
                      updateLabel(label.id, { name: e.target.value })
                    }
                    placeholder="Label name"
                    className="text-[13px] flex-1 h-8"
                    required
                  />

                  {/* Description */}
                  <Input
                    value={label.description ?? ""}
                    onChange={(e) =>
                      updateLabel(label.id, {
                        description: e.target.value || null,
                      })
                    }
                    placeholder="Description"
                    className="text-[13px] flex-1 h-8"
                  />

                  {/* Group selector */}
                  <Select
                    value={label.group ?? "__ungrouped__"}
                    onValueChange={(val) =>
                      updateLabel(label.id, {
                        group: val === "__ungrouped__" ? null : val,
                      })
                    }
                  >
                    <SelectTrigger className="w-[120px] h-8 text-[13px]">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="__ungrouped__">Ungrouped</SelectItem>
                      {groups.map((g) => (
                        <SelectItem key={g.id} value={g.name}>
                          {g.name || "(empty)"}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>

                  {/* Reorder buttons */}
                  <div className="flex flex-col gap-0.5">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      onClick={() => moveLabel(label.id, "up")}
                      aria-label="Move up"
                    >
                      <ChevronUp className="size-3" />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      onClick={() => moveLabel(label.id, "down")}
                      aria-label="Move down"
                    >
                      <ChevronDown className="size-3" />
                    </Button>
                  </div>

                  {/* Delete */}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    onClick={() => removeLabel(label.id)}
                    aria-label="Remove label"
                  >
                    <Trash2 className="size-3" />
                  </Button>
                </div>
              ))}
            </div>
          );
        })}
      </div>

      {/* Actions */}
      <div className="flex justify-end gap-2 pt-2">
        <Button
          type="button"
          variant="outline"
          onClick={onCancel}
          disabled={isLoading}
          className="text-[12px] font-medium"
        >
          Cancel
        </Button>
        <Button
          type="submit"
          variant="highlight"
          disabled={!isValid || isLoading}
          className="text-[12px] font-medium"
        >
          {isLoading ? "Saving..." : initialData ? "Update" : "Create"}
        </Button>
      </div>
    </form>
  );
}
