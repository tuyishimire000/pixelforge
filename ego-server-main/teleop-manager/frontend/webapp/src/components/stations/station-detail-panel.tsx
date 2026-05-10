import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ScrollArea } from "@/components/ui/scroll-area";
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
import { StatusDot } from "@/components/stations/status-dot";
import { useStation, useStationEvents, useApproveStation, useUpdateStation } from "@/lib/api/stations";
import { useFacilities } from "@/lib/api/facilities";
import type { Station, StationEvent } from "@/lib/types";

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

// ---- Detail row ----

function DetailRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between items-start py-2 border-b border-border last:border-0">
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className="text-sm text-right max-w-[60%]">{children}</span>
    </div>
  );
}

// ---- Overview tab ----

function OverviewTab({ station }: { station: Station }) {
  const approveMutation = useApproveStation();
  const updateStation = useUpdateStation();
  const { data: facilities } = useFacilities();

  function handleFacilityChange(value: string) {
    const facilityId = value === "none" ? null : value;
    updateStation.mutate({ id: station.id, data: { facility_id: facilityId } });
  }

  return (
    <div className="space-y-4">
      <DetailRow label="Name">
        <span className="font-medium">{station.name}</span>
      </DetailRow>

      <DetailRow label="Type">
        <Badge variant="chip">
          {station.station_type === "bimanual" ? "Bimanual" : "Single Arm"}
        </Badge>
      </DetailRow>

      <DetailRow label="Facility">
        {facilities && facilities.length > 0 ? (
          <Select
            value={station.facility_id ?? "none"}
            onValueChange={handleFacilityChange}
            disabled={updateStation.isPending}
          >
            <SelectTrigger className="h-7 w-auto min-w-[120px] text-xs">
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

      <DetailRow label="Status">
        <StatusDot status={station.status} lastHeartbeat={station.last_heartbeat} />
      </DetailRow>

      {/* Approval controls */}
      <DetailRow label="Approval">
        {station.approval_status === "pending" ? (
          <div className="flex items-center gap-2">
            <Badge
              variant="inline"
              className="bg-amber-500/15 text-amber-600"
            >
              Pending
            </Badge>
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
          <Badge
            variant="inline"
            className={
              station.approval_status === "approved"
                ? "bg-emerald-500/15 text-emerald-600"
                : "bg-red-500/15 text-red-600"
            }
          >
            {station.approval_status === "approved" ? "Approved" : "Rejected"}
          </Badge>
        )}
      </DetailRow>

      <DetailRow label="Operator">
        {station.current_operator_id ? (
          <span className="font-mono text-xs">{station.current_operator_id.slice(0, 8)}</span>
        ) : (
          <span className="text-muted-foreground">None</span>
        )}
      </DetailRow>

      <DetailRow label="Current Task">
        {station.current_task_context ? (
          <div className="flex flex-col items-end gap-0.5">
            <span className="text-sm font-medium">{station.current_task_context.dataset_name}</span>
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

      <DetailRow label="Last Heartbeat">
        {formatRelativeTime(station.last_heartbeat)}
      </DetailRow>

      <DetailRow label="IP Address">
        {station.ip_address ? (
          <span className="font-mono text-xs">{station.ip_address}</span>
        ) : (
          <span className="text-muted-foreground">N/A</span>
        )}
      </DetailRow>

      <DetailRow label="Registered">
        {formatDate(station.registered_at)}
      </DetailRow>

      <DetailRow label="Fingerprint">
        {station.hardware_fingerprint ? (
          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="font-mono text-xs cursor-help">
                  {station.hardware_fingerprint.slice(0, 16)}...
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
    </div>
  );
}

// ---- Events tab ----

function EventItem({ event }: { event: StationEvent }) {
  return (
    <div className="flex flex-col gap-1 py-3 border-b border-border last:border-0">
      <div className="flex items-center justify-between">
        <Badge variant="inline">{event.event_type}</Badge>
        <span className="text-xs text-muted-foreground">
          {formatRelativeTime(event.created_at)}
        </span>
      </div>
      {event.payload && Object.keys(event.payload).length > 0 && (
        <pre className="text-xs text-muted-foreground bg-surface rounded-md p-2 overflow-x-auto font-mono mt-1">
          {JSON.stringify(event.payload, null, 2)}
        </pre>
      )}
    </div>
  );
}

function EventsTab({ stationId }: { stationId: string }) {
  const { data: events, isLoading } = useStationEvents(stationId, { limit: 50 });

  if (isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="space-y-2 py-3 border-b border-border">
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-3 w-full" />
          </div>
        ))}
      </div>
    );
  }

  if (!events || events.length === 0) {
    return (
      <div className="py-8 text-center text-muted-foreground text-sm">
        No events recorded for this station.
      </div>
    );
  }

  return (
    <ScrollArea className="h-[calc(100vh-280px)]">
      <div className="pr-4">
        {events.map((event) => (
          <EventItem key={event.id} event={event} />
        ))}
      </div>
    </ScrollArea>
  );
}

// ---- Main panel ----

interface StationDetailPanelProps {
  stationId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function StationDetailPanel({
  stationId,
  open,
  onOpenChange,
}: StationDetailPanelProps) {
  const { data: station, isLoading } = useStation(stationId);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-[540px] sm:max-w-[540px] overflow-y-auto">
        {isLoading || !station ? (
          <SheetHeader>
            <SheetTitle>
              <Skeleton className="h-6 w-40" />
            </SheetTitle>
            <div className="text-muted-foreground text-sm">
              <Skeleton className="h-4 w-60" />
            </div>
          </SheetHeader>
        ) : (
          <>
            <SheetHeader>
              <SheetTitle>{station.name}</SheetTitle>
              <SheetDescription>
                Station details and management
              </SheetDescription>
            </SheetHeader>

            <div className="px-4 pb-4">
              <Tabs defaultValue="overview">
                <TabsList className="w-full">
                  <TabsTrigger value="overview" className="flex-1">
                    Overview
                  </TabsTrigger>
                  <TabsTrigger value="events" className="flex-1">
                    Events
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="overview">
                  <OverviewTab station={station} />
                </TabsContent>

                <TabsContent value="events">
                  <EventsTab stationId={station.id} />
                </TabsContent>
              </Tabs>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
