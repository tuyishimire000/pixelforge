// Create Model dialog — extracted from pages/models.tsx.

import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useCreateModel } from "@/lib/api/models";
import type { Model, ModelType, CheckpointSource } from "@/lib/types";

interface CreateModelFormState {
  name: string;
  model_type: ModelType;
  checkpoint_source: CheckpointSource;
  version: string;
  description: string;
  checkpoint_path: string;
  hf_repo_id: string;
  hf_revision: string;
  min_vram_mb: string;
  checkpoint_size_bytes: string;
  checkpoint_sha256: string;
  tags: string;
  input_shape: string;
  output_shape: string;
}

const INITIAL_FORM: CreateModelFormState = {
  name: "",
  model_type: "smolvla",
  checkpoint_source: "minio",
  version: "",
  description: "",
  checkpoint_path: "",
  hf_repo_id: "",
  hf_revision: "",
  min_vram_mb: "",
  checkpoint_size_bytes: "",
  checkpoint_sha256: "",
  tags: "",
  input_shape: "",
  output_shape: "",
};

export function CreateModelDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [form, setForm] = useState<CreateModelFormState>(INITIAL_FORM);
  const [error, setError] = useState<string | null>(null);
  const createModel = useCreateModel();

  function updateField<K extends keyof CreateModelFormState>(
    field: K,
    value: CreateModelFormState[K],
  ) {
    setForm((prev) => ({ ...prev, [field]: value }));
  }

  function handleClose() {
    setForm(INITIAL_FORM);
    setError(null);
    onOpenChange(false);
  }

  function parseOptionalJson(text: string): Record<string, unknown> | null {
    if (!text.trim()) return null;
    try {
      return JSON.parse(text);
    } catch {
      throw new Error("Invalid JSON");
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    if (!form.name.trim()) {
      setError("Name is required.");
      return;
    }

    if (form.checkpoint_source === "minio" && !form.checkpoint_path.trim()) {
      setError("Checkpoint path is required for MinIO source.");
      return;
    }
    if (form.checkpoint_source === "huggingface" && !form.hf_repo_id.trim()) {
      setError("HuggingFace repo ID is required for HuggingFace source.");
      return;
    }

    // Build payload
    let inputShape: Record<string, unknown> | null = null;
    let outputShape: Record<string, unknown> | null = null;
    try {
      inputShape = parseOptionalJson(form.input_shape);
    } catch {
      setError("Input Shape must be valid JSON.");
      return;
    }
    try {
      outputShape = parseOptionalJson(form.output_shape);
    } catch {
      setError("Output Shape must be valid JSON.");
      return;
    }

    const payload: Record<string, unknown> = {
      name: form.name.trim(),
      model_type: form.model_type,
      checkpoint_source: form.checkpoint_source,
    };

    if (form.version.trim()) payload.version = form.version.trim();
    if (form.description.trim()) payload.description = form.description.trim();

    if (form.checkpoint_source === "minio") {
      if (form.checkpoint_path.trim()) payload.checkpoint_path = form.checkpoint_path.trim();
    } else {
      if (form.hf_repo_id.trim()) payload.hf_repo_id = form.hf_repo_id.trim();
      if (form.hf_revision.trim()) payload.hf_revision = form.hf_revision.trim();
    }

    if (form.min_vram_mb.trim()) {
      const parsed = parseInt(form.min_vram_mb, 10);
      if (isNaN(parsed) || parsed < 0) {
        setError("Min VRAM must be a non-negative integer (MB).");
        return;
      }
      payload.min_vram_mb = parsed;
    }

    if (form.checkpoint_size_bytes.trim()) {
      const parsed = parseInt(form.checkpoint_size_bytes, 10);
      if (isNaN(parsed) || parsed < 0) {
        setError("Checkpoint size must be a non-negative integer (bytes).");
        return;
      }
      payload.checkpoint_size_bytes = parsed;
    }

    if (form.checkpoint_sha256.trim()) payload.checkpoint_sha256 = form.checkpoint_sha256.trim();

    if (form.tags.trim()) {
      payload.tags = form.tags.split(",").map((t) => t.trim()).filter(Boolean);
    }

    if (inputShape) payload.input_shape = inputShape;
    if (outputShape) payload.output_shape = outputShape;

    createModel.mutate(payload as Partial<Model>, {
      onSuccess: () => {
        toast.success("Model registered");
        handleClose();
      },
      onError: (err) => {
        setError(err.message || "Failed to register model.");
      },
    });
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Register Model</DialogTitle>
          <DialogDescription>
            Register a VLA model for evaluation. Fields marked with * are required.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-5">
          {/* Required fields */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="model-name">Name *</Label>
              <Input
                id="model-name"
                placeholder="My VLA Model"
                value={form.name}
                onChange={(e) => updateField("name", e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="model-version">Version</Label>
              <Input
                id="model-version"
                placeholder="v1.0"
                value={form.version}
                onChange={(e) => updateField("version", e.target.value)}
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label>Model Type *</Label>
              <Select
                value={form.model_type}
                onValueChange={(v) => updateField("model_type", v as ModelType)}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="smolvla">SmolVLA</SelectItem>
                  <SelectItem value="openpi">OpenPI</SelectItem>
                  <SelectItem value="xvla">xVLA</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Checkpoint Source *</Label>
              <Select
                value={form.checkpoint_source}
                onValueChange={(v) => updateField("checkpoint_source", v as CheckpointSource)}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="minio">MinIO (S3)</SelectItem>
                  <SelectItem value="huggingface">HuggingFace Hub</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          {/* Conditional checkpoint fields */}
          {form.checkpoint_source === "minio" ? (
            <div className="space-y-2">
              <Label htmlFor="checkpoint-path">Checkpoint Path *</Label>
              <Input
                id="checkpoint-path"
                placeholder="models/my-model/v1/"
                value={form.checkpoint_path}
                onChange={(e) => updateField("checkpoint_path", e.target.value)}
              />
              <p className="text-xs text-muted-foreground">S3/MinIO path to model checkpoint files.</p>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="hf-repo">HuggingFace Repo ID *</Label>
                <Input
                  id="hf-repo"
                  placeholder="username/model-name"
                  value={form.hf_repo_id}
                  onChange={(e) => updateField("hf_repo_id", e.target.value)}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="hf-revision">Revision</Label>
                <Input
                  id="hf-revision"
                  placeholder="main"
                  value={form.hf_revision}
                  onChange={(e) => updateField("hf_revision", e.target.value)}
                />
              </div>
            </div>
          )}

          <div className="space-y-2">
            <Label htmlFor="model-description">Description</Label>
            <Textarea
              id="model-description"
              placeholder="Describe the model, training details, intended use..."
              value={form.description}
              onChange={(e) => updateField("description", e.target.value)}
              rows={3}
            />
          </div>

          {/* Hardware requirements */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="min-vram">Min VRAM (MB)</Label>
              <Input
                id="min-vram"
                type="number"
                placeholder="8192"
                value={form.min_vram_mb}
                onChange={(e) => updateField("min_vram_mb", e.target.value)}
              />
              <p className="text-xs text-muted-foreground">Minimum GPU VRAM required to load this model.</p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="checkpoint-size">Checkpoint Size (bytes)</Label>
              <Input
                id="checkpoint-size"
                type="number"
                placeholder="5000000000"
                value={form.checkpoint_size_bytes}
                onChange={(e) => updateField("checkpoint_size_bytes", e.target.value)}
              />
            </div>
          </div>

          <div className="space-y-2">
            <Label htmlFor="checkpoint-sha">SHA-256</Label>
            <Input
              id="checkpoint-sha"
              placeholder="e3b0c44298fc1c149afb..."
              value={form.checkpoint_sha256}
              onChange={(e) => updateField("checkpoint_sha256", e.target.value)}
              className="font-mono text-xs"
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="model-tags">Tags</Label>
            <Input
              id="model-tags"
              placeholder="manipulation, bimanual, pick-and-place"
              value={form.tags}
              onChange={(e) => updateField("tags", e.target.value)}
            />
            <p className="text-xs text-muted-foreground">Comma-separated list of tags.</p>
          </div>

          {/* Advanced: shapes */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="input-shape">Input Shape (JSON)</Label>
              <Textarea
                id="input-shape"
                placeholder='{"images": [3, 224, 224], "state": [14]}'
                value={form.input_shape}
                onChange={(e) => updateField("input_shape", e.target.value)}
                rows={2}
                className="font-mono text-xs"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="output-shape">Output Shape (JSON)</Label>
              <Textarea
                id="output-shape"
                placeholder='{"action": [14]}'
                value={form.output_shape}
                onChange={(e) => updateField("output_shape", e.target.value)}
                rows={2}
                className="font-mono text-xs"
              />
            </div>
          </div>

          {error && (
            <p className="text-sm text-destructive">{error}</p>
          )}

          <DialogFooter>
            <Button type="button" variant="ghost" onClick={handleClose}>
              Cancel
            </Button>
            <Button type="submit" variant="highlight" disabled={createModel.isPending}>
              {createModel.isPending ? "Registering..." : "Register Model"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
