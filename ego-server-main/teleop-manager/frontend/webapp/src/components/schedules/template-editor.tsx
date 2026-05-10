import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { X, Plus } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { Input } from "@/components/ui/input";
import { Search, X as SearchX } from "lucide-react";
import { useUsers } from "@/lib/api/collections";
import { useUpdateTemplate } from "@/lib/api/schedules";
import { getSchedulableUsers } from "@/lib/schedule-utils";
import { SHIFT_LABELS, DAY_LABELS } from "@/lib/types";
import type { ShiftTemplate, ShiftType, User } from "@/lib/types";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

const SHIFT_ORDER: ShiftType[] = ["morning", "afternoon", "night"];

interface Entry {
  day_of_week: number;
  shift_type: ShiftType;
  operator_id: string;
}

interface TemplateEditorProps {
  template: ShiftTemplate;
  onDone: () => void;
}

export function TemplateEditor({ template, onDone }: TemplateEditorProps) {
  const { data: users, isLoading: usersLoading } = useUsers();
  const updateTemplate = useUpdateTemplate();

  const [entries, setEntries] = useState<Entry[]>(
    template.entries.map((e) => ({
      day_of_week: e.day_of_week,
      shift_type: e.shift_type as ShiftType,
      operator_id: e.operator_id,
    })),
  );
  const [addingSlot, setAddingSlot] = useState<{ day: number; shift: ShiftType } | null>(null);
  const [addSearch, setAddSearch] = useState("");

  const operators = getSchedulableUsers(users ?? []);
  const opMap = Object.fromEntries((users ?? []).map((u: User) => [u.id, u.display_name]));

  function getEntries(day: number, shift: ShiftType) {
    return entries.filter((e) => e.day_of_week === day && e.shift_type === shift);
  }

  function addEntry(day: number, shift: ShiftType, operatorId: string) {
    const exists = entries.some(
      (e) => e.day_of_week === day && e.shift_type === shift && e.operator_id === operatorId,
    );
    if (!exists) {
      setEntries([...entries, { day_of_week: day, shift_type: shift, operator_id: operatorId }]);
    }
    setAddingSlot(null);
  }

  function removeEntry(day: number, shift: ShiftType, operatorId: string) {
    setEntries(
      entries.filter(
        (e) => !(e.day_of_week === day && e.shift_type === shift && e.operator_id === operatorId),
      ),
    );
  }

  function handleSave() {
    updateTemplate.mutate(
      { id: template.id, entries },
      {
        onSuccess: () => {
          toast.success("Template updated");
          onDone();
        },
        onError: () => toast.error("Failed to update template"),
      },
    );
  }

  return (
    <div>
      <div className="overflow-x-auto">
        <div className="grid grid-cols-[80px_repeat(7,1fr)] gap-px min-w-[700px]">
          {/* Header */}
          <div />
          {DAY_LABELS.map((day, i) => (
            <div key={i} className="text-center py-1.5">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                {day}
              </div>
            </div>
          ))}

          {/* Grid */}
          {SHIFT_ORDER.map((shiftType) => (
            <>
              <div
                key={`label-${shiftType}`}
                className="flex flex-col justify-center pr-2 text-right"
              >
                <div className="text-[11px] font-semibold">{SHIFT_LABELS[shiftType].label}</div>
                <div className="text-[10px] text-muted-foreground">{SHIFT_LABELS[shiftType].time}</div>
              </div>
              {Array.from({ length: 7 }, (_, dayIdx) => {
                const cellEntries = getEntries(dayIdx, shiftType);
                const assignedIds = new Set(cellEntries.map((e) => e.operator_id));
                return (
                  <div
                    key={`${dayIdx}-${shiftType}`}
                    className="min-h-[60px] rounded-md border border-border/50 bg-card p-1"
                  >
                    <div className="flex flex-wrap gap-1">
                      {cellEntries.map((e) => (
                        <Badge
                          key={e.operator_id}
                          variant="pill"
                          className="text-[10px] pr-0.5 gap-0.5 bg-blue-500/10 text-blue-600 dark:text-blue-400"
                        >
                          {opMap[e.operator_id] ?? e.operator_id.slice(0, 6)}
                          <button
                            className="ml-0.5 rounded-full p-0.5 hover:bg-foreground/10"
                            onClick={() => removeEntry(dayIdx, shiftType, e.operator_id)}
                          >
                            <X className="size-2.5" />
                          </button>
                        </Badge>
                      ))}
                      <button
                        className="text-[10px] text-muted-foreground/50 hover:text-muted-foreground px-1"
                        onClick={() => setAddingSlot({ day: dayIdx, shift: shiftType })}
                      >
                        <Plus className="size-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </>
          ))}
        </div>
      </div>

      <div className="flex justify-end gap-2 mt-4">
        <Button variant="outline" size="sm" onClick={onDone}>
          Cancel
        </Button>
        <Button
          variant="highlight"
          size="sm"
          disabled={updateTemplate.isPending}
          onClick={handleSave}
        >
          Save Template
        </Button>
      </div>

      {/* Add operator dialog */}
      {addingSlot && (
        <Dialog open onOpenChange={() => { setAddingSlot(null); setAddSearch(""); }}>
          <DialogContent className="max-w-xs">
            <DialogHeader>
              <DialogTitle className="text-sm">
                Add operator - {DAY_LABELS[addingSlot.day]} {SHIFT_LABELS[addingSlot.shift].label}
              </DialogTitle>
            </DialogHeader>
            <div className="relative">
              <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
              <Input
                className="pl-7 pr-7 h-8 text-[13px]"
                placeholder="Search operators..."
                value={addSearch}
                onChange={(e) => setAddSearch(e.target.value)}
              />
              {addSearch && (
                <button
                  className="absolute right-2 top-1/2 -translate-y-1/2"
                  onClick={() => setAddSearch("")}
                >
                  <SearchX className="size-3.5 text-muted-foreground" />
                </button>
              )}
            </div>
            <div className="space-y-1 max-h-[300px] overflow-y-auto">
              {usersLoading ? (
                <Skeleton className="h-8" />
              ) : (
                operators
                  .filter((u: User) => {
                    const assignedIds = new Set(
                      getEntries(addingSlot.day, addingSlot.shift).map((e) => e.operator_id),
                    );
                    if (assignedIds.has(u.id)) return false;
                    if (!addSearch) return true;
                    const q = addSearch.toLowerCase();
                    return u.display_name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q);
                  })
                  .map((u: User) => (
                    <Button
                      key={u.id}
                      variant="ghost"
                      size="sm"
                      className="w-full justify-start text-[13px]"
                      onClick={() => { addEntry(addingSlot.day, addingSlot.shift, u.id); setAddSearch(""); }}
                    >
                      {u.display_name}
                    </Button>
                  ))
              )}
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
