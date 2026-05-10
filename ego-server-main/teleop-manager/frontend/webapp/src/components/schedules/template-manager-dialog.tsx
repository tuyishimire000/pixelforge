import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Trash2, Plus, Check } from "lucide-react";
import {
  useShiftTemplates,
  useCreateTemplate,
  useDeleteTemplate,
  useUpdateTemplate,
} from "@/lib/api/schedules";
import { toast } from "sonner";
import type { ShiftTemplate } from "@/lib/types";
import { TemplateEditor } from "./template-editor";

interface TemplateManagerDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function TemplateManagerDialog({ open, onOpenChange }: TemplateManagerDialogProps) {
  const { data: templates, isLoading } = useShiftTemplates();
  const createTemplate = useCreateTemplate();
  const deleteTemplate = useDeleteTemplate();
  const updateTemplate = useUpdateTemplate();
  const [newName, setNewName] = useState("");
  const [editing, setEditing] = useState<ShiftTemplate | null>(null);

  function handleCreate() {
    if (!newName.trim()) return;
    createTemplate.mutate(
      { name: newName.trim() },
      {
        onSuccess: () => {
          setNewName("");
          toast.success("Template created");
        },
        onError: () => toast.error("Failed to create template"),
      },
    );
  }

  function handleDelete(id: string) {
    deleteTemplate.mutate(id, {
      onSuccess: () => toast.success("Template deleted"),
      onError: () => toast.error("Failed to delete template"),
    });
  }

  function handleToggleActive(t: ShiftTemplate) {
    updateTemplate.mutate(
      { id: t.id, is_active: !t.is_active },
      {
        onSuccess: () => toast.success(t.is_active ? "Template deactivated" : "Template activated"),
      },
    );
  }

  if (editing) {
    return (
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="max-w-4xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Edit: {editing.name}</DialogTitle>
          </DialogHeader>
          <TemplateEditor
            template={editing}
            onDone={() => setEditing(null)}
          />
        </DialogContent>
      </Dialog>
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Shift Templates</DialogTitle>
        </DialogHeader>

        <div className="flex gap-2 mb-4">
          <Input
            placeholder="New template name..."
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleCreate()}
            className="text-[13px]"
          />
          <Button
            size="sm"
            variant="highlight"
            disabled={!newName.trim() || createTemplate.isPending}
            onClick={handleCreate}
          >
            <Plus className="size-4" />
          </Button>
        </div>

        <div className="space-y-2 max-h-[400px] overflow-y-auto">
          {isLoading ? (
            [1, 2, 3].map((i) => <Skeleton key={i} className="h-12" />)
          ) : (templates ?? []).length === 0 ? (
            <p className="text-[12px] text-muted-foreground text-center py-6">No templates yet</p>
          ) : (
            (templates ?? []).map((t) => (
              <div
                key={t.id}
                className="flex items-center justify-between p-2.5 rounded-md border border-border/50 hover:border-border"
              >
                <div
                  className="flex-1 cursor-pointer"
                  onClick={() => setEditing(t)}
                >
                  <div className="text-[13px] font-medium">{t.name}</div>
                  <div className="text-[11px] text-muted-foreground">
                    {t.entries.length} slot{t.entries.length !== 1 ? "s" : ""}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-7"
                    onClick={() => handleToggleActive(t)}
                  >
                    <Check className={`size-3.5 ${t.is_active ? "text-emerald-500" : "text-muted-foreground/30"}`} />
                  </Button>
                  {t.is_active && (
                    <Badge variant="pill" className="text-[9px] bg-emerald-500/10 text-emerald-600">
                      active
                    </Badge>
                  )}
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-7 text-destructive"
                    onClick={() => handleDelete(t.id)}
                  >
                    <Trash2 className="size-3.5" />
                  </Button>
                </div>
              </div>
            ))
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
