// Model detail page with full metadata, checkpoint info, and deactivation.

import { useParams, useNavigate } from "react-router-dom";
import { ArrowLeft, Power } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { DetailRow } from "@/components/ui/detail-row";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { useModel, useDeleteModel } from "@/lib/api/models";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { formatBytes } from "@/lib/format";
import { useState } from "react";
import type { ModelType, CheckpointSource } from "@/lib/types";

// ---- Helpers ----

const MODEL_TYPE_LABELS: Record<ModelType, string> = {
  openpi: "OpenPI",
  xvla: "xVLA",
  smolvla: "SmolVLA",
};

const CHECKPOINT_SOURCE_LABELS: Record<CheckpointSource, string> = {
  minio: "MinIO",
  huggingface: "HuggingFace Hub",
};

function formatVram(mb: number | null): string {
  if (mb === null) return "Not specified";
  return `${mb.toLocaleString()} MB`;
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "--";
  return new Date(iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function truncateHash(hash: string | null): string {
  if (!hash) return "Not set";
  if (hash.length <= 16) return hash;
  return `${hash.slice(0, 16)}...`;
}

// ---- Main page ----

export function ModelDetailPage() {
  const { modelId } = useParams<{ modelId: string }>();
  const navigate = useNavigate();
  const [confirmDeactivate, setConfirmDeactivate] = useState(false);

  const { data: model, isLoading } = useModel(modelId ?? null);
  const deleteModel = useDeleteModel();

  useBreadcrumb(
    model
      ? [
          { label: "Models", href: "/models" },
          { label: model.name },
        ]
      : [],
  );

  function handleDeactivate() {
    if (!model) return;
    deleteModel.mutate(model.id, {
      onSuccess: () => {
        toast.success("Model deactivated");
        navigate("/models");
      },
      onError: (err) => {
        toast.error(err.message || "Failed to deactivate model");
      },
    });
  }

  if (isLoading || !model) {
    return (
      <div className="space-y-6">
        <div className="flex items-center gap-4">
          <Skeleton className="h-8 w-8 rounded" />
          <Skeleton className="h-8 w-48" />
        </div>
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const hasConfig = model.config && Object.keys(model.config).length > 0;
  const hasInputShape = model.input_shape && Object.keys(model.input_shape).length > 0;
  const hasOutputShape = model.output_shape && Object.keys(model.output_shape).length > 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center gap-4">
        <Button
          variant="ghost"
          size="icon"
          onClick={() => navigate("/models")}
          className="shrink-0"
        >
          <ArrowLeft className="size-4" />
        </Button>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="text-2xl font-serif font-bold truncate">
              {model.name}
            </h1>
            {model.version && (
              <Badge variant="chip">{model.version}</Badge>
            )}
            <Badge variant="chip">
              {MODEL_TYPE_LABELS[model.model_type] || model.model_type}
            </Badge>
            {!model.is_active && (
              <Badge variant="inline" className="bg-red-500/15 text-red-600">
                Inactive
              </Badge>
            )}
          </div>
          {model.description && (
            <p className="text-sm text-muted-foreground mt-1">
              {model.description}
            </p>
          )}
        </div>
        {model.is_active && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => setConfirmDeactivate(true)}
            className="shrink-0 text-destructive hover:text-destructive"
          >
            <Power className="size-3.5 mr-1" />
            Deactivate
          </Button>
        )}
      </div>

      {/* Details grid */}
      <div className="grid gap-6 md:grid-cols-2">
        {/* Checkpoint Info Card */}
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Checkpoint Info</CardTitle>
          </CardHeader>
          <CardContent className="space-y-0">
            <DetailRow label="Source">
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
            </DetailRow>
            {model.checkpoint_source === "minio" ? (
              <DetailRow label="Checkpoint Path">
                {model.checkpoint_path ? (
                  <span className="font-mono text-xs break-all">{model.checkpoint_path}</span>
                ) : (
                  <span className="text-muted-foreground">Not set</span>
                )}
              </DetailRow>
            ) : (
              <>
                <DetailRow label="HF Repo ID">
                  {model.hf_repo_id ? (
                    <span className="font-mono text-xs">{model.hf_repo_id}</span>
                  ) : (
                    <span className="text-muted-foreground">Not set</span>
                  )}
                </DetailRow>
                <DetailRow label="HF Revision">
                  {model.hf_revision || <span className="text-muted-foreground">main</span>}
                </DetailRow>
              </>
            )}
            <DetailRow label="Checkpoint Size">
              {model.checkpoint_size_bytes
                ? formatBytes(model.checkpoint_size_bytes)
                : "Unknown"}
            </DetailRow>
            <DetailRow label="SHA-256">
              {model.checkpoint_sha256 ? (
                <span className="font-mono text-xs cursor-help" title={model.checkpoint_sha256}>
                  {truncateHash(model.checkpoint_sha256)}
                </span>
              ) : (
                <span className="text-muted-foreground">Not set</span>
              )}
            </DetailRow>
          </CardContent>
        </Card>

        {/* Metadata Card */}
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Metadata</CardTitle>
          </CardHeader>
          <CardContent className="space-y-0">
            <DetailRow label="Min VRAM">
              {formatVram(model.min_vram_mb)}
            </DetailRow>
            <DetailRow label="Tags">
              {model.tags && model.tags.length > 0 ? (
                <div className="flex flex-wrap gap-1 justify-end">
                  {model.tags.map((tag) => (
                    <Badge key={tag} variant="chip" className="text-[10px]">
                      {tag}
                    </Badge>
                  ))}
                </div>
              ) : (
                <span className="text-muted-foreground">None</span>
              )}
            </DetailRow>
            <DetailRow label="Created">
              {formatDate(model.created_at)}
            </DetailRow>
            <DetailRow label="Updated">
              {formatDate(model.updated_at)}
            </DetailRow>
            <DetailRow label="Created By">
              {model.created_by ? (
                <span className="font-mono text-xs">{model.created_by.slice(0, 8)}</span>
              ) : (
                <span className="text-muted-foreground">Unknown</span>
              )}
            </DetailRow>
          </CardContent>
        </Card>
      </div>

      {/* Input/Output Shape */}
      {(hasInputShape || hasOutputShape) && (
        <div className="grid gap-6 md:grid-cols-2">
          {hasInputShape && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Input Shape</CardTitle>
              </CardHeader>
              <CardContent>
                <pre className="text-xs bg-surface rounded-md p-3 overflow-x-auto font-mono">
                  {JSON.stringify(model.input_shape, null, 2)}
                </pre>
              </CardContent>
            </Card>
          )}
          {hasOutputShape && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Output Shape</CardTitle>
              </CardHeader>
              <CardContent>
                <pre className="text-xs bg-surface rounded-md p-3 overflow-x-auto font-mono">
                  {JSON.stringify(model.output_shape, null, 2)}
                </pre>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {/* Config JSON */}
      {hasConfig && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Config</CardTitle>
          </CardHeader>
          <CardContent>
            <pre className="text-xs bg-surface rounded-md p-3 overflow-x-auto font-mono max-h-96">
              {JSON.stringify(model.config, null, 2)}
            </pre>
          </CardContent>
        </Card>
      )}

      {/* Deactivate confirmation dialog */}
      <AlertDialog open={confirmDeactivate} onOpenChange={setConfirmDeactivate}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Deactivate Model</AlertDialogTitle>
            <AlertDialogDescription>
              This will soft-delete "{model.name}". The model will no longer appear in listings
              or be available for new evaluations. This can be reversed by an admin.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDeactivate}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              {deleteModel.isPending ? "Deactivating..." : "Deactivate"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
