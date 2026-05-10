// Models management page with registration form.

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Plus, Brain } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useModels } from "@/lib/api/models";
import { CreateModelDialog } from "@/components/models/create-model-dialog";
import type { ModelType, CheckpointSource } from "@/lib/types";

// ---- Helpers ----

const MODEL_TYPE_LABELS: Record<ModelType, string> = {
  openpi: "OpenPI",
  xvla: "xVLA",
  smolvla: "SmolVLA",
};

const CHECKPOINT_SOURCE_LABELS: Record<CheckpointSource, string> = {
  minio: "MinIO",
  huggingface: "HuggingFace",
};

function formatVram(mb: number | null): string {
  if (mb === null) return "--";
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)} GB`;
  return `${mb.toLocaleString()} MB`;
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "--";
  return new Date(iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

// ---- Models list page ----

export function ModelsPage() {
  const { data: models, isLoading } = useModels();
  const [dialogOpen, setDialogOpen] = useState(false);
  const navigate = useNavigate();

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-serif font-bold">Models</h1>
          <p className="text-muted-foreground mt-1">
            Register and manage VLA models for evaluation.
          </p>
        </div>
        <Button variant="highlight" onClick={() => setDialogOpen(true)}>
          <Plus className="size-4" />
          Register Model
        </Button>
      </div>

      {/* Loading state */}
      {isLoading && (
        <div className="space-y-3">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      )}

      {/* Empty state */}
      {!isLoading && (!models || models.length === 0) && (
        <Card>
          <CardContent className="py-16 flex flex-col items-center justify-center">
            <Brain className="size-10 text-muted-foreground/40 mb-4" />
            <p className="text-muted-foreground">
              No models registered yet. Register your first model to get started.
            </p>
          </CardContent>
        </Card>
      )}

      {/* Models table */}
      {!isLoading && models && models.length > 0 && (
        <Card>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Version</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Source</TableHead>
                <TableHead>Min VRAM</TableHead>
                <TableHead>Created</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {models.map((model) => (
                <TableRow
                  key={model.id}
                  className="cursor-pointer"
                  onClick={() => navigate(`/models/${model.id}`)}
                >
                  <TableCell className="font-medium">{model.name}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {model.version || "--"}
                  </TableCell>
                  <TableCell>
                    <Badge variant="chip">
                      {MODEL_TYPE_LABELS[model.model_type] || model.model_type}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Badge
                      variant="inline"
                      className={
                        model.checkpoint_source === "huggingface"
                          ? "bg-amber-500/15 text-amber-600"
                          : "bg-blue-500/15 text-blue-600"
                      }
                    >
                      {CHECKPOINT_SOURCE_LABELS[model.checkpoint_source] || model.checkpoint_source}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {formatVram(model.min_vram_mb)}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {formatDate(model.created_at)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      {/* Create model dialog */}
      <CreateModelDialog open={dialogOpen} onOpenChange={setDialogOpen} />
    </div>
  );
}
