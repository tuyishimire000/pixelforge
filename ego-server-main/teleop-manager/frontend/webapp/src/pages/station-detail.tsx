import { useState } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Cpu, Pencil, Save, X, Archive, RotateCcw, ArrowUpFromLine, Circle, Cable, Camera } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { DetailRow } from "@/components/ui/detail-row";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Tooltip,
  TooltipTrigger,
  TooltipContent,
  TooltipProvider,
} from "@/components/ui/tooltip";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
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
import { StatusDot } from "@/components/stations/status-dot";
import { RobotConfigDisplay } from "@/components/tasks/robot-config-display";
import { UploadDetailTable } from "@/components/uploads/upload-detail-table";
import { useStation, useApproveStation, useUpdateStation, useArchiveStation, useRestoreStation } from "@/lib/api/stations";
import { useFacilities } from "@/lib/api/facilities";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import type { Station, StationType } from "@/lib/types";
import { useRole } from "@/hooks/use-role";
import { toast } from "sonner";
import { ApiError } from "@/lib/api-client";

// ---- Helpers ----

function formatDate(iso: string | null): string {
  if (!iso) return "N/A";
  return new Date(iso).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatRelativeTime(iso: string | null): string {
  if (!iso) return "Never";
  const diffMs = Date.now() - new Date(iso).getTime();
  if (diffMs < 0) return "Just now";
  const seconds = Math.floor(diffMs / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

// ---- Approval badge ----

function ApprovalBadge({ status }: { status: string }) {
  if (status === "pending") {
    return (
      <Badge variant="inline" className="bg-amber-500/15 text-amber-600">
        Pending
      </Badge>
    );
  }
  if (status === "approved") {
    return (
      <Badge variant="inline" className="bg-emerald-500/15 text-emerald-600">
        Approved
      </Badge>
    );
  }
  return (
    <Badge variant="inline" className="bg-red-500/15 text-red-600">
      Rejected
    </Badge>
  );
}

// ---- Live activity card ----

function LiveActivityCard({ station }: { station: Station }) {
  const isOnline = station.last_heartbeat &&
    (Date.now() - new Date(station.last_heartbeat).getTime()) < 15_000;

  if (!isOnline) return null;

  const rec = station.recording_status;
  const uploads = station.upload_queue_depth;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Circle className="size-4" />
          Live Activity
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-0">
        <DetailRow label="Recording">
          {rec?.is_recording ? (
            <span className="text-blue-600 dark:text-blue-400 font-medium">
              Episode {rec.episode_index} &middot; {rec.frame_count} frames &middot; {formatDurationShort(rec.duration_secs)}
            </span>
          ) : rec?.state === "finalizing" ? (
            <span className="text-amber-600 dark:text-amber-400">
              Finalizing episode {rec.episode_index}
            </span>
          ) : (
            <span className="text-muted-foreground">Not recording</span>
          )}
        </DetailRow>
        <DetailRow label="Upload Queue">
          {uploads != null && uploads > 0 ? (
            <span className="inline-flex items-center gap-1">
              <ArrowUpFromLine className="size-3.5" />
              {uploads} episode{uploads !== 1 ? "s" : ""} pending
            </span>
          ) : (
            <span className="text-muted-foreground">Empty</span>
          )}
        </DetailRow>
      </CardContent>
    </Card>
  );
}

// ---- GPU card (static + live) ----

function GpuCard({ station }: { station: Station }) {
  const gpuInfo = station.gpu_info as Record<string, unknown> | null;
  if (!gpuInfo || !gpuInfo.available) return null;

  const isOnline = station.last_heartbeat &&
    (Date.now() - new Date(station.last_heartbeat).getTime()) < 15_000;
  const live = isOnline ? station.gpu_live_stats : null;
  const vramTotal = gpuInfo.vram_total_mb as number;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Cpu className="size-4" />
          GPU
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-0">
        <DetailRow label="GPU">
          <span className="font-medium">{gpuInfo.name as string}</span>
        </DetailRow>
        <DetailRow label="Total VRAM">
          {vramTotal.toLocaleString()} MB
        </DetailRow>
        {live ? (
          <>
            <DetailRow label="Utilization">
              <span className="tabular-nums font-medium">
                {Math.round(live.gpu_utilization_pct)}%
              </span>
            </DetailRow>
            <DetailRow label="VRAM Used">
              <span className="tabular-nums">
                {(live.vram_used_mb / 1024).toFixed(1)} / {(vramTotal / 1024).toFixed(1)} GB
                <span className="text-muted-foreground ml-1">
                  ({Math.round((live.vram_used_mb / vramTotal) * 100)}%)
                </span>
              </span>
            </DetailRow>
            <DetailRow label="Temperature">
              <span className="tabular-nums">{Math.round(live.temperature_c)}°C</span>
            </DetailRow>
          </>
        ) : (
          <>
            <DetailRow label="CUDA Version">
              {(gpuInfo.cuda_version as string) || "N/A"}
            </DetailRow>
            <DetailRow label="Driver">
              {(gpuInfo.driver_version as string) || "N/A"}
            </DetailRow>
          </>
        )}
      </CardContent>
    </Card>
  );
}

// ---- Connected hardware card ----

function ConnectedHardwareCard({ station }: { station: Station }) {
  const isOnline = station.last_heartbeat &&
    (Date.now() - new Date(station.last_heartbeat).getTime()) < 15_000;

  if (!isOnline || !station.connected_hardware) return null;

  const { can_interfaces, cameras } = station.connected_hardware;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Cable className="size-4" />
          Connected Hardware
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {can_interfaces.length > 0 && (
          <div>
            <p className="text-xs font-medium text-muted-foreground mb-2">CAN Interfaces</p>
            <div className="space-y-0">
              {can_interfaces.map((iface) => (
                <div key={iface.name} className="flex items-center justify-between py-1.5 border-b border-border last:border-0">
                  <div className="flex items-center gap-2">
                    <span className={`size-2 rounded-full ${iface.state === "up" ? "bg-emerald-500" : "bg-red-500"}`} />
                    <span className="text-sm font-mono">{iface.name}</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {iface.device_role && <Badge variant="chip">{iface.device_role}</Badge>}
                    {iface.arm_role && <Badge variant="inline" className="bg-blue-500/15 text-blue-600">{iface.arm_role}</Badge>}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
        {cameras.length > 0 && (
          <div>
            <p className="text-xs font-medium text-muted-foreground mb-2">Cameras</p>
            <div className="space-y-0">
              {cameras.map((cam) => (
                <div key={cam.device_id} className="flex items-center justify-between py-1.5 border-b border-border last:border-0">
                  <div className="flex items-center gap-2">
                    <Camera className="size-3.5 text-muted-foreground" />
                    <span className="text-sm">{cam.name}</span>
                  </div>
                  {cam.assigned_role ? (
                    <Badge variant="inline" className="bg-emerald-500/15 text-emerald-600">{cam.assigned_role}</Badge>
                  ) : (
                    <span className="text-xs text-muted-foreground">Unassigned</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
        {can_interfaces.length === 0 && cameras.length === 0 && (
          <p className="text-sm text-muted-foreground">No hardware detected</p>
        )}
      </CardContent>
    </Card>
  );
}

function formatDurationShort(secs: number): string {
  if (secs < 60) return `${Math.floor(secs)}s`;
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m}m ${s}s`;
}

// ---- Overview tab ----

function OverviewTab({ station, isAdmin }: { station: Station; isAdmin: boolean }) {
  const approveMutation = useApproveStation();
  const updateStation = useUpdateStation();
  const { data: facilities } = useFacilities();

  const [editing, setEditing] = useState(false);
  const [draftName, setDraftName] = useState(station.name);
  const [draftDescription, setDraftDescription] = useState(station.description ?? "");
  const [draftType, setDraftType] = useState<StationType>(station.station_type);

  function handleEdit() {
    setDraftName(station.name);
    setDraftDescription(station.description ?? "");
    setDraftType(station.station_type);
    setEditing(true);
  }

  function handleCancel() {
    setEditing(false);
  }

  function handleSave() {
    if (!draftName.trim()) return;
    updateStation.mutate(
      {
        id: station.id,
        data: {
          name: draftName.trim(),
          description: draftDescription.trim() || null,
          station_type: draftType,
        },
      },
      { onSuccess: () => setEditing(false) },
    );
  }

  function handleFacilityChange(value: string) {
    const facilityId = value === "none" ? null : value;
    updateStation.mutate({ id: station.id, data: { facility_id: facilityId } });
  }

  return (
    <div className="grid gap-6 md:grid-cols-2">
      {/* Station Info Card */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="text-base">Station Info</CardTitle>
            {isAdmin && (
              editing ? (
                <div className="flex gap-2">
                  <Button size="sm" variant="ghost" onClick={handleCancel} disabled={updateStation.isPending}>
                    <X className="size-3.5 mr-1" /> Cancel
                  </Button>
                  <Button size="sm" variant="highlight" onClick={handleSave} disabled={updateStation.isPending || !draftName.trim()}>
                    <Save className="size-3.5 mr-1" /> Save
                  </Button>
                </div>
              ) : (
                <Button size="sm" variant="ghost" onClick={handleEdit}>
                  <Pencil className="size-3.5 mr-1" /> Edit
                </Button>
              )
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-0">
          <DetailRow label="Name">
            {editing ? (
              <Input
                value={draftName}
                onChange={(e) => setDraftName(e.target.value)}
                className="h-7 text-sm w-full max-w-[200px]"
              />
            ) : (
              <span className="font-medium">{station.name}</span>
            )}
          </DetailRow>
          <DetailRow label="Description">
            {editing ? (
              <Textarea
                value={draftDescription}
                onChange={(e) => setDraftDescription(e.target.value)}
                className="text-sm min-h-[60px] w-full max-w-[200px]"
                rows={2}
              />
            ) : (
              station.description || <span className="text-muted-foreground">No description</span>
            )}
          </DetailRow>
          <DetailRow label="Type">
            {editing ? (
              <Select value={draftType} onValueChange={(v) => setDraftType(v as StationType)}>
                <SelectTrigger className="h-7 w-auto min-w-[140px] text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="single_arm">Single Arm</SelectItem>
                  <SelectItem value="bimanual">Bimanual</SelectItem>
                  <SelectItem value="teleop">Teleop</SelectItem>
                </SelectContent>
              </Select>
            ) : (
              <Badge variant="chip">
                {station.station_type === "bimanual" ? "Bimanual" : station.station_type === "teleop" ? "Teleop" : "Single Arm"}
              </Badge>
            )}
          </DetailRow>
          <DetailRow label="Facility">
            {facilities && facilities.length > 0 ? (
              <Select
                value={station.facility_id ?? "none"}
                onValueChange={handleFacilityChange}
                disabled={updateStation.isPending}
              >
                <SelectTrigger className="h-7 w-auto min-w-[140px] text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">Unassigned</SelectItem>
                  {facilities.map((f) => (
                    <SelectItem key={f.id} value={f.id}>
                      {f.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <span className="text-muted-foreground">
                {station.facility_id ? station.facility_id.slice(0, 8) : "Unassigned"}
              </span>
            )}
          </DetailRow>
          <DetailRow label="Registered">
            {formatDate(station.registered_at)}
          </DetailRow>
          <DetailRow label="Created">
            {formatDate(station.created_at)}
          </DetailRow>
        </CardContent>
      </Card>

      {/* Status & Approval Card */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Status & Approval</CardTitle>
        </CardHeader>
        <CardContent className="space-y-0">
          <DetailRow label="Status">
            <StatusDot status={station.status} lastHeartbeat={station.last_heartbeat} />
          </DetailRow>
          <DetailRow label="Last Heartbeat">
            {formatRelativeTime(station.last_heartbeat)}
          </DetailRow>
          <DetailRow label="Approval">
            {station.approval_status === "pending" ? (
              <div className="flex items-center gap-2">
                <ApprovalBadge status="pending" />
                <Button
                  size="xs"
                  variant="highlight"
                  disabled={approveMutation.isPending}
                  onClick={() =>
                    approveMutation.mutate({
                      id: station.id,
                      approval_status: "approved",
                    })
                  }
                >
                  Approve
                </Button>
                <Button
                  size="xs"
                  variant="destructive"
                  disabled={approveMutation.isPending}
                  onClick={() =>
                    approveMutation.mutate({
                      id: station.id,
                      approval_status: "rejected",
                    })
                  }
                >
                  Reject
                </Button>
              </div>
            ) : (
              <ApprovalBadge status={station.approval_status} />
            )}
          </DetailRow>
          <DetailRow label="Operator">
            {station.current_operator ? (
              <div className="flex flex-col items-end gap-0.5">
                <span className="font-medium">{station.current_operator.name}</span>
                <span className="text-xs text-muted-foreground">{station.current_operator.email}</span>
              </div>
            ) : (
              <span className="text-muted-foreground">None</span>
            )}
          </DetailRow>
          <DetailRow label="Current Task">
            {station.current_task_context ? (
              <div className="flex flex-col items-end gap-0.5">
                <span className="font-medium">{station.current_task_context.dataset_name}</span>
                <span className="text-xs text-muted-foreground">
                  {station.current_task_context.completed_episodes}/{station.current_task_context.target_episodes} episodes
                </span>
              </div>
            ) : (
              <span className="text-muted-foreground">None</span>
            )}
          </DetailRow>
          <DetailRow label="Dora Session">
            {station.dora_session ? (
              <Badge variant="inline" className={
                station.dora_session.state === "running"
                  ? "bg-emerald-500/15 text-emerald-600"
                  : station.dora_session.state === "crashed"
                  ? "bg-red-500/15 text-red-600"
                  : station.dora_session.state === "starting" || station.dora_session.state === "stopping"
                  ? "bg-amber-500/15 text-amber-600"
                  : ""
              }>
                {station.dora_session.state}
              </Badge>
            ) : (
              <span className="text-muted-foreground">N/A</span>
            )}
          </DetailRow>
          <DetailRow label="App Version">
            {station.app_version ? (
              <span className="font-mono text-xs">v{station.app_version}</span>
            ) : (
              <span className="text-muted-foreground">N/A</span>
            )}
          </DetailRow>
          <DetailRow label="IP Address">
            {station.ip_address ? (
              <span className="font-mono text-xs">{station.ip_address}</span>
            ) : (
              <span className="text-muted-foreground">N/A</span>
            )}
          </DetailRow>
          <DetailRow label="Fingerprint">
            {station.hardware_fingerprint ? (
              <TooltipProvider>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <span className="font-mono text-xs cursor-help">
                      {station.hardware_fingerprint.slice(0, 16)}…
                    </span>
                  </TooltipTrigger>
                  <TooltipContent>
                    <span className="font-mono text-xs break-all">
                      {station.hardware_fingerprint}
                    </span>
                  </TooltipContent>
                </Tooltip>
              </TooltipProvider>
            ) : (
              <span className="text-muted-foreground">N/A</span>
            )}
          </DetailRow>
        </CardContent>
      </Card>

      {/* Live Activity Card */}
      <LiveActivityCard station={station} />

      {/* Connected Hardware */}
      <ConnectedHardwareCard station={station} />

      {/* GPU Information */}
      <GpuCard station={station} />

      {/* Hardware Config Summary */}
      {station.hardware_config && Object.keys(station.hardware_config).length > 0 && (
        <Card className="md:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">Hardware Config Summary</CardTitle>
          </CardHeader>
          <CardContent>
            <RobotConfigDisplay config={station.hardware_config} />
          </CardContent>
        </Card>
      )}
    </div>
  );
}

// ---- Upload History tab ----

function UploadHistoryTab({ stationId }: { stationId: string }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Upload History</CardTitle>
      </CardHeader>
      <CardContent>
        <UploadDetailTable stationId={stationId} />
      </CardContent>
    </Card>
  );
}

// ---- Tab constants ----

const TAB_VALUES = ["overview", "uploads", "episodes"] as const;
type TabValue = (typeof TAB_VALUES)[number];

// ---- Main page ----

export function StationDetailPage() {
  const { stationId } = useParams<{ stationId: string }>();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { isAdmin } = useRole();
  const archiveMutation = useArchiveStation();
  const restoreMutation = useRestoreStation();
  const [archiveOpen, setArchiveOpen] = useState(false);

  const currentTab = (TAB_VALUES.includes(searchParams.get("tab") as TabValue)
    ? searchParams.get("tab")!
    : "overview") as TabValue;

  const { data: station, isLoading } = useStation(stationId ?? null);

  useBreadcrumb(
    station
      ? [
          { label: "Stations", href: "/stations" },
          { label: station.name || "Unnamed Station" },
        ]
      : []
  );

  function handleArchive() {
    if (!station) return;
    archiveMutation.mutate(station.id, {
      onSuccess: () => {
        toast.success("Station archived");
        setArchiveOpen(false);
        navigate("/stations");
      },
      onError: (err) => {
        toast.error(err instanceof ApiError ? err.message : "Failed to archive station");
      },
    });
  }

  function handleRestore() {
    if (!station) return;
    restoreMutation.mutate(station.id, {
      onSuccess: () => {
        toast.success("Station restored");
      },
      onError: (err) => {
        toast.error(err instanceof ApiError ? err.message : "Failed to restore station");
      },
    });
  }

  if (isLoading || !station) {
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

  return (
    <div className="space-y-6">
      {/* Archived banner */}
      {station.is_archived && (
        <div className="flex items-center justify-between rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3">
          <p className="text-sm text-amber-700 dark:text-amber-400">
            This station is archived and hidden from the default list.
          </p>
          {isAdmin && (
            <Button
              size="sm"
              variant="outline"
              onClick={handleRestore}
              disabled={restoreMutation.isPending}
            >
              <RotateCcw className="size-3.5 mr-1" />
              {restoreMutation.isPending ? "Restoring..." : "Restore"}
            </Button>
          )}
        </div>
      )}

      {/* Header */}
      <div className="flex items-center gap-4">
        <Button
          variant="ghost"
          size="icon"
          onClick={() => navigate("/stations")}
          className="shrink-0"
        >
          <ArrowLeft className="size-4" />
        </Button>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="text-2xl font-serif font-bold truncate">
              {station.name}
            </h1>
            <StatusDot status={station.status} lastHeartbeat={station.last_heartbeat} />
            <ApprovalBadge status={station.approval_status} />
            <span className="text-sm text-muted-foreground">
              {formatRelativeTime(station.last_heartbeat)}
            </span>
          </div>
          {station.description && (
            <p className="text-sm text-muted-foreground mt-1 truncate">
              {station.description}
            </p>
          )}
        </div>
        {isAdmin && !station.is_archived && (
          <Button
            variant="destructive"
            size="sm"
            onClick={() => setArchiveOpen(true)}
            className="shrink-0"
          >
            <Archive className="size-3.5 mr-1" />
            Archive
          </Button>
        )}
      </div>

      {/* Tabs */}
      <Tabs
        value={currentTab}
        onValueChange={(value) => {
          setSearchParams((prev) => {
            const next = new URLSearchParams(prev);
            if (value === "overview") {
              next.delete("tab");
            } else {
              next.set("tab", value);
            }
            return next;
          });
        }}
      >
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="uploads">Upload History</TabsTrigger>
          <TabsTrigger value="episodes">Episodes</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="mt-6">
          <OverviewTab station={station} isAdmin={isAdmin} />
        </TabsContent>

        <TabsContent value="uploads" className="mt-6">
          <UploadHistoryTab stationId={station.id} />
        </TabsContent>

        <TabsContent value="episodes" className="mt-6">
          <Card>
            <CardContent className="py-12 text-center">
              <p className="text-muted-foreground">
                Coming soon — episode history for this station.
              </p>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* Archive confirmation dialog */}
      <AlertDialog open={archiveOpen} onOpenChange={setArchiveOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Archive Station</AlertDialogTitle>
            <AlertDialogDescription>
              This will hide <strong>{station.name}</strong> from the stations list.
              The station and its data will be preserved and can be restored later.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleArchive}
              disabled={archiveMutation.isPending}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              {archiveMutation.isPending ? "Archiving..." : "Archive"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
