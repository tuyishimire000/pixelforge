// Facilities management tab: table + create/edit/delete dialogs.

import { useState, useEffect, useCallback } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { ClipboardPaste, Pencil, Plus, Trash2 } from "lucide-react";
import { DataTable } from "@/components/data-table/data-table";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogCancel,
  AlertDialogAction,
} from "@/components/ui/alert-dialog";
import {
  useFacilities,
  useCreateFacility,
  useUpdateFacility,
  useDeleteFacility,
} from "@/lib/api/facilities";
import type { FacilityCreatePayload } from "@/lib/api/facilities";
import type { Facility } from "@/lib/types";
import { useRole } from "@/hooks/use-role";
import { toast } from "sonner";
import { ApiError } from "@/lib/api-client";

// ---- Columns ----

const facilityColumns: ColumnDef<Facility, unknown>[] = [
  {
    accessorKey: "name",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Name" />
    ),
    cell: ({ row }) => (
      <span className="font-medium">{row.getValue<string>("name")}</span>
    ),
  },
  {
    accessorKey: "tailscale_ip",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Tailscale IP" />
    ),
    cell: ({ row }) => {
      const ip = row.getValue<string | null>("tailscale_ip");
      return ip ? (
        <span className="font-mono text-xs">{ip}</span>
      ) : (
        <span className="text-muted-foreground">-</span>
      );
    },
  },
  {
    accessorKey: "minio_bucket",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="MinIO Bucket" />
    ),
    cell: ({ row }) => (
      <Badge variant="chip">{row.getValue<string>("minio_bucket")}</Badge>
    ),
  },
  {
    accessorKey: "station_count",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Stations" />
    ),
    cell: ({ row }) => (
      <span className="tabular-nums">{row.getValue<number>("station_count")}</span>
    ),
  },
  {
    accessorKey: "created_at",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Created" />
    ),
    cell: ({ row }) => {
      const date = new Date(row.getValue<string>("created_at"));
      return (
        <span className="text-sm text-muted-foreground">
          {date.toLocaleDateString()}
        </span>
      );
    },
  },
];

// ---- Config text parser ----

/** Env var → form field key */
const ENV_FIELD_MAP: Record<string, string> = {
  MINIO_INTERNAL_ENDPOINT: "minio_internal_endpoint",
  MINIO_EXTERNAL_ENDPOINT: "minio_external_endpoint",
  MINIO_ACCESS_KEY: "minio_access_key",
  MINIO_SECRET_KEY: "minio_secret_key",
  MINIO_BUCKET: "minio_bucket",
  MINIO_REGION: "minio_region",
};

/** Strip ANSI escape codes */
const ANSI_RE = /\x1b\[[0-9;]*m/g;

function parseFacilityConfig(text: string): Record<string, string> {
  const clean = text.replace(ANSI_RE, "");
  const env: Record<string, string> = {};
  const labels: Record<string, string> = {};

  for (const raw of clean.split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;

    if (line.includes("=")) {
      const idx = line.indexOf("=");
      const key = line.slice(0, idx).trim();
      const value = line.slice(idx + 1).trim();
      if (key === key.toUpperCase() && key.includes("_")) {
        env[key] = value;
        continue;
      }
    }

    if (line.includes(":")) {
      const idx = line.indexOf(":");
      const label = line.slice(0, idx).trim().toLowerCase();
      const value = line.slice(idx + 1).trim();
      if (value) labels[label] = value;
    }
  }

  const result: Record<string, string> = {};

  for (const [envKey, field] of Object.entries(ENV_FIELD_MAP)) {
    if (env[envKey]) result[field] = env[envKey];
  }

  // MINIO_ENDPOINT as fallback for both
  if (env.MINIO_ENDPOINT) {
    result.minio_internal_endpoint ??= env.MINIO_ENDPOINT;
    result.minio_external_endpoint ??= env.MINIO_ENDPOINT;
  }

  // Label-style fallbacks
  if (labels["tailscale endpoint"]) {
    result.minio_internal_endpoint ??= labels["tailscale endpoint"];
    result.minio_external_endpoint ??= labels["tailscale endpoint"];
  }
  if (labels["service key"]) result.minio_access_key ??= labels["service key"];
  if (labels["service secret"]) result.minio_secret_key ??= labels["service secret"];
  if (labels["bucket"]) result.minio_bucket ??= labels["bucket"];

  // Extract tailscale_ip from 100.x.x.x endpoints
  for (const field of ["minio_internal_endpoint", "minio_external_endpoint"] as const) {
    if (result[field] && !result.tailscale_ip) {
      try {
        const hostname = new URL(result[field]).hostname;
        if (hostname.startsWith("100.")) result.tailscale_ip = hostname;
      } catch { /* not a URL */ }
    }
  }

  return result;
}

/** Extract a Tailscale IP (100.x.x.x) from a URL, or return null. */
function extractTailscaleIp(url: string): string | null {
  try {
    const { hostname } = new URL(url);
    if (hostname.startsWith("100.")) return hostname;
  } catch { /* not a valid URL */ }
  return null;
}

// ---- Facility Form Dialog ----

interface FacilityFormDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  facility?: Facility | null;
}

function FacilityFormDialog({ open, onOpenChange, facility }: FacilityFormDialogProps) {
  const createMutation = useCreateFacility();
  const updateMutation = useUpdateFacility();
  const isEdit = !!facility;

  const [name, setName] = useState("");
  const [tailscaleIp, setTailscaleIp] = useState("");
  const [minioInternalEndpoint, setMinioInternalEndpoint] = useState("");
  const [minioExternalEndpoint, setMinioExternalEndpoint] = useState("");
  const [minioAccessKey, setMinioAccessKey] = useState("");
  const [minioSecretKey, setMinioSecretKey] = useState("");
  const [minioBucket, setMinioBucket] = useState("");
  const [minioRegion, setMinioRegion] = useState("");
  const [rawConfig, setRawConfig] = useState("");
  const [pasteOpen, setPasteOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  /** Update endpoint and auto-fill tailscale IP if it's a 100.x address. */
  const handleEndpointChange = useCallback(
    (setter: (v: string) => void, value: string) => {
      setter(value);
      const ip = extractTailscaleIp(value);
      if (ip) setTailscaleIp(ip);
    },
    [],
  );

  const handlePasteConfig = useCallback((text: string) => {
    setRawConfig(text);
    if (!text.trim()) return;
    const parsed = parseFacilityConfig(text);
    if (parsed.minio_internal_endpoint) setMinioInternalEndpoint(parsed.minio_internal_endpoint);
    if (parsed.minio_external_endpoint) setMinioExternalEndpoint(parsed.minio_external_endpoint);
    if (parsed.minio_access_key) setMinioAccessKey(parsed.minio_access_key);
    if (parsed.minio_secret_key) setMinioSecretKey(parsed.minio_secret_key);
    if (parsed.minio_bucket) setMinioBucket(parsed.minio_bucket);
    if (parsed.minio_region) setMinioRegion(parsed.minio_region);
    if (parsed.tailscale_ip) setTailscaleIp(parsed.tailscale_ip);
    toast.success("Config parsed — review fields below");
  }, []);

  function populateForm() {
    if (facility) {
      setName(facility.name);
      setTailscaleIp(facility.tailscale_ip ?? "");
      setMinioInternalEndpoint(facility.minio_internal_endpoint);
      setMinioExternalEndpoint(facility.minio_external_endpoint);
      setMinioAccessKey(facility.minio_access_key);
      setMinioSecretKey(facility.minio_secret_key);
      setMinioBucket(facility.minio_bucket);
      setMinioRegion(facility.minio_region);
    } else {
      setName("");
      setTailscaleIp("");
      setMinioInternalEndpoint("");
      setMinioExternalEndpoint("");
      setMinioAccessKey("");
      setMinioSecretKey("");
      setMinioBucket("");
      setMinioRegion("");
    }
    setRawConfig("");
    setPasteOpen(false);
    setError(null);
  }

  // Populate form when dialog opens (covers both controlled and uncontrolled open)
  useEffect(() => {
    if (open) populateForm();
  }, [open]);

  function handleOpenChange(nextOpen: boolean) {
    onOpenChange(nextOpen);
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) {
      setError("Name is required.");
      return;
    }
    setError(null);

    const payload: FacilityCreatePayload = {
      name: name.trim(),
      tailscale_ip: tailscaleIp.trim() || null,
    };

    const minioInternal = minioInternalEndpoint.trim();
    const minioExternal = minioExternalEndpoint.trim();
    const minioKey = minioAccessKey.trim();
    const minioSecret = minioSecretKey.trim();
    const bucket = minioBucket.trim();
    const region = minioRegion.trim();

    if (minioInternal) payload.minio_internal_endpoint = minioInternal;
    if (minioExternal) payload.minio_external_endpoint = minioExternal;
    if (minioKey) payload.minio_access_key = minioKey;
    if (minioSecret) payload.minio_secret_key = minioSecret;
    if (bucket) payload.minio_bucket = bucket;
    if (region) payload.minio_region = region;

    const onError = (err: Error) => {
      setError(err instanceof ApiError ? err.message : `Failed to ${isEdit ? "update" : "create"} facility.`);
    };

    if (isEdit) {
      updateMutation.mutate(
        { id: facility.id, data: payload },
        {
          onSuccess: () => {
            toast.success("Facility updated");
            onOpenChange(false);
          },
          onError,
        },
      );
    } else {
      createMutation.mutate(payload, {
        onSuccess: () => {
          toast.success("Facility created");
          onOpenChange(false);
        },
        onError,
      });
    }
  }

  const isPending = createMutation.isPending || updateMutation.isPending;

  const showPasteCol = !isEdit && pasteOpen;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className={showPasteCol ? "max-w-3xl" : "max-w-lg"}>
        <DialogHeader>
          <DialogTitle>{isEdit ? "Edit Facility" : "Create Facility"}</DialogTitle>
          <DialogDescription>
            {isEdit
              ? "Update the facility configuration."
              : "Add a new facility with its MinIO storage configuration."}
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit}>
          <div className={showPasteCol ? "grid grid-cols-2 gap-6" : ""}>
            {/* Left column: paste area (create mode only) */}
            {!isEdit && (
              <div className={showPasteCol ? "space-y-2" : "mb-4"}>
                {!pasteOpen ? (
                  <button
                    type="button"
                    className="flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
                    onClick={() => setPasteOpen(true)}
                  >
                    <ClipboardPaste className="size-3.5" />
                    Paste setup output
                  </button>
                ) : (
                  <>
                    <div className="flex items-center justify-between">
                      <Label>Setup output</Label>
                      <button
                        type="button"
                        className="text-xs text-muted-foreground hover:text-foreground transition-colors"
                        onClick={() => setPasteOpen(false)}
                      >
                        Hide
                      </button>
                    </div>
                    <Textarea
                      value={rawConfig}
                      onChange={(e) => handlePasteConfig(e.target.value)}
                      placeholder={"Paste facility-setup.sh output...\n\nMINIO_ENDPOINT=http://100.x.x.x:9000\nMINIO_ACCESS_KEY=teleop-svc-...\nMINIO_SECRET_KEY=...\nMINIO_BUCKET=teleop-staging\nMINIO_REGION=us-east-1"}
                      className="font-mono text-xs h-full min-h-[280px] resize-none"
                    />
                  </>
                )}
              </div>
            )}

            {/* Right column (or full width): form fields */}
            <div className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="fac-name">Name *</Label>
                <Input
                  id="fac-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g., Boston Lab"
                  autoFocus
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="fac-tailscale">Tailscale IP</Label>
                <Input
                  id="fac-tailscale"
                  value={tailscaleIp}
                  onChange={(e) => setTailscaleIp(e.target.value)}
                  placeholder="100.x.x.x"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-2">
                  <Label htmlFor="fac-minio-int">Internal Endpoint</Label>
                  <Input
                    id="fac-minio-int"
                    value={minioInternalEndpoint}
                    onChange={(e) => handleEndpointChange(setMinioInternalEndpoint, e.target.value)}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="fac-minio-ext">External Endpoint</Label>
                  <Input
                    id="fac-minio-ext"
                    value={minioExternalEndpoint}
                    onChange={(e) => handleEndpointChange(setMinioExternalEndpoint, e.target.value)}
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-2">
                  <Label htmlFor="fac-minio-key">Access Key</Label>
                  <Input
                    id="fac-minio-key"
                    value={minioAccessKey}
                    onChange={(e) => setMinioAccessKey(e.target.value)}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="fac-minio-secret">Secret Key</Label>
                  <Input
                    id="fac-minio-secret"
                    type="password"
                    value={minioSecretKey}
                    onChange={(e) => setMinioSecretKey(e.target.value)}
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-2">
                  <Label htmlFor="fac-bucket">Bucket</Label>
                  <Input
                    id="fac-bucket"
                    value={minioBucket}
                    onChange={(e) => setMinioBucket(e.target.value)}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="fac-region">Region</Label>
                  <Input
                    id="fac-region"
                    value={minioRegion}
                    onChange={(e) => setMinioRegion(e.target.value)}
                  />
                </div>
              </div>
            </div>
          </div>

          {error && <p className="text-sm text-destructive mt-4">{error}</p>}

          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="highlight" disabled={isPending}>
              {isPending
                ? isEdit ? "Saving..." : "Creating..."
                : isEdit ? "Save Changes" : "Create Facility"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---- Delete Confirmation ----

interface DeleteDialogProps {
  facility: Facility | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

function FacilityDeleteDialog({ facility, open, onOpenChange }: DeleteDialogProps) {
  const deleteMutation = useDeleteFacility();

  function handleDelete() {
    if (!facility) return;
    deleteMutation.mutate(facility.id, {
      onSuccess: () => {
        toast.success("Facility deleted");
        onOpenChange(false);
      },
      onError: (err) => {
        toast.error(err instanceof ApiError ? err.message : "Failed to delete facility");
      },
    });
  }

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete Facility</AlertDialogTitle>
          <AlertDialogDescription>
            Are you sure you want to delete <strong>{facility?.name}</strong>?
            This action cannot be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            onClick={handleDelete}
            className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
          >
            {deleteMutation.isPending ? "Deleting..." : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

// ---- Main Tab Component ----

export function FacilitiesTab() {
  const { data: facilities, isLoading } = useFacilities();
  const { isAdmin } = useRole();
  const [formOpen, setFormOpen] = useState(false);
  const [editFacility, setEditFacility] = useState<Facility | null>(null);
  const [deleteFacility, setDeleteFacility] = useState<Facility | null>(null);

  // Add action column for admin
  const columns = isAdmin
    ? [
        ...facilityColumns,
        {
          id: "actions",
          cell: ({ row }: { row: { original: Facility } }) => {
            const f = row.original;
            return (
              <div className="flex items-center gap-1 justify-end">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={(e) => {
                    e.stopPropagation();
                    setEditFacility(f);
                  }}
                >
                  <Pencil className="size-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={f.station_count > 0}
                  onClick={(e) => {
                    e.stopPropagation();
                    setDeleteFacility(f);
                  }}
                >
                  <Trash2 className="size-3.5" />
                </Button>
              </div>
            );
          },
          enableSorting: false,
        } satisfies ColumnDef<Facility, unknown>,
      ]
    : facilityColumns;

  return (
    <div className="space-y-4">
      {isAdmin && (
        <div className="flex justify-end">
          <Button variant="highlight" size="sm" onClick={() => setFormOpen(true)}>
            <Plus className="size-4" />
            Add Facility
          </Button>
        </div>
      )}

      <DataTable
        columns={columns}
        data={facilities ?? []}
        isLoading={isLoading}
        filterColumn="name"
        filterPlaceholder="Search facilities..."
      />

      {/* Create dialog */}
      <FacilityFormDialog
        open={formOpen}
        onOpenChange={setFormOpen}
      />

      {/* Edit dialog */}
      <FacilityFormDialog
        open={!!editFacility}
        onOpenChange={(open) => { if (!open) setEditFacility(null); }}
        facility={editFacility}
      />

      {/* Delete confirmation */}
      <FacilityDeleteDialog
        facility={deleteFacility}
        open={!!deleteFacility}
        onOpenChange={(open) => { if (!open) setDeleteFacility(null); }}
      />
    </div>
  );
}
