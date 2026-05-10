import { useState, useMemo } from "react";
import type { RowSelectionState } from "@tanstack/react-table";
import { useNavigate } from "react-router-dom";
import { ListChecks, Plus } from "lucide-react";
import { DataTable } from "@/components/data-table/data-table";
import { createSelectColumn } from "@/components/data-table/select-column";
import { stationColumns, facilityColumn, taskCollectionColumn, type StationCollectionInfo } from "@/components/stations/station-columns";
import { StationDetailPanel } from "@/components/stations/station-detail-panel";
import { StationBatchToolbar } from "@/components/stations/station-batch-toolbar";
import { FacilitiesTab } from "@/components/stations/facilities-tab";
import { StationCreateDialog } from "@/components/stations/station-create-dialog";
import { useStations } from "@/lib/api/stations";
import { useFacilities } from "@/lib/api/facilities";
import { useCollections, useTasks } from "@/lib/api/collections";
import { resolveStatus, type ResolvedStatus } from "@/components/stations/status-dot";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";

import type { Station } from "@/lib/types";
import { useRole } from "@/hooks/use-role";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";

type FilterKey = "all" | ResolvedStatus | "pending";

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: "all", label: "All" },
  { key: "recording", label: "Recording" },
  { key: "active", label: "Online" },
  { key: "idle", label: "Idle" },
  { key: "error", label: "Error" },
  { key: "offline", label: "Offline" },
  { key: "pending", label: "Pending Approval" },
];

export function StationsPage() {
  const { data: stations, isLoading } = useStations();
  const { data: facilities } = useFacilities();
  const { data: collections } = useCollections();
  const { data: tasks } = useTasks();
  const { isAdmin } = useRole();
  const [filter, setFilter] = useState<FilterKey>("all");
  const [facilityFilter, setFacilityFilter] = useState<string>("all");
  const navigate = useNavigate();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [batchMode, setBatchMode] = useState(false);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});
  const [createOpen, setCreateOpen] = useState(false);

  const filtered = useMemo(() => {
    if (!stations) return [];
    let result = stations;

    // Status filter
    if (filter === "pending") {
      result = result.filter((s) => s.approval_status === "pending");
    } else if (filter !== "all") {
      result = result.filter(
        (s) => resolveStatus(s.status, s.last_heartbeat) === filter
      );
    }

    // Facility filter
    if (facilityFilter !== "all") {
      if (facilityFilter === "none") {
        result = result.filter((s) => !s.facility_id);
      } else {
        result = result.filter((s) => s.facility_id === facilityFilter);
      }
    }

    return result;
  }, [stations, filter, facilityFilter]);

  const showBatchOption = filter === "pending";

  const facilityNames = useMemo(() => {
    const map = new Map<string, string>();
    if (facilities) {
      for (const f of facilities) map.set(f.id, f.name);
    }
    return map;
  }, [facilities]);

  const stationCollections = useMemo(() => {
    const map = new Map<string, StationCollectionInfo>();
    if (!collections || !tasks) return map;
    const taskMap = new Map(tasks.map((t) => [t.id, t.name]));
    const activeStatuses = new Set(["assigned", "in_progress", "paused"]);
    for (const c of collections) {
      if (!c.assigned_station_id || !activeStatuses.has(c.status)) continue;
      const taskName = taskMap.get(c.task_id);
      if (!taskName) continue;
      map.set(c.assigned_station_id, {
        collectionName: c.name,
        taskName,
        completedEpisodes: c.completed_episodes,
        targetEpisodes: c.target_episodes,
        status: c.status,
      });
    }
    return map;
  }, [collections, tasks]);

  const columnsWithFacility = useMemo(() => {
    const cols = [...stationColumns];
    // Insert task/collection column after operator (before hardware)
    const operatorIdx = cols.findIndex((c) => c.id === "operator");
    if (operatorIdx !== -1) {
      cols.splice(operatorIdx + 1, 0, taskCollectionColumn(stationCollections));
    } else {
      cols.push(taskCollectionColumn(stationCollections));
    }
    if (facilityNames.size === 0) return cols;
    // Insert facility column after station_type
    const typeIdx = cols.findIndex((c) => "accessorKey" in c && c.accessorKey === "station_type");
    cols.splice(typeIdx + 1, 0, facilityColumn(facilityNames));
    return cols;
  }, [facilityNames, stationCollections]);

  const columns = useMemo(() => {
    return batchMode && showBatchOption
      ? [createSelectColumn<Station>(), ...columnsWithFacility]
      : columnsWithFacility;
  }, [batchMode, showBatchOption, columnsWithFacility]);

  // Pre-compute filter badge counts once when stations change
  const filterCounts = useMemo(() => {
    if (!stations) return {} as Record<FilterKey, number>;
    const counts: Partial<Record<FilterKey, number>> = {};
    for (const { key } of FILTERS) {
      if (key === "all") continue;
      counts[key] =
        key === "pending"
          ? stations.filter((s) => s.approval_status === "pending").length
          : stations.filter((s) => resolveStatus(s.status, s.last_heartbeat) === key).length;
    }
    return counts as Record<FilterKey, number>;
  }, [stations]);

  const selectedItems = useMemo(() => {
    return Object.keys(rowSelection)
      .filter((key) => rowSelection[key])
      .map((key) => filtered[Number(key)])
      .filter(Boolean) as Station[];
  }, [rowSelection, filtered]);

  function handleRowClick(station: Station) {
    if (batchMode && showBatchOption) return;
    navigate(`/stations/${station.id}`);
  }

  function handleToggleBatch() {
    setBatchMode((prev) => {
      if (prev) setRowSelection({});
      return !prev;
    });
  }

  function handleBatchComplete() {
    setRowSelection({});
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-serif font-bold">Stations</h1>
          <p className="text-muted-foreground mt-1">
            Monitor your station fleet and manage facilities.
          </p>
        </div>
        {isAdmin && (
          <Button variant="highlight" size="sm" onClick={() => setCreateOpen(true)}>
            <Plus className="size-4 mr-1" />
            Create Station
          </Button>
        )}
      </div>

      <Tabs defaultValue="stations">
        <TabsList>
          <TabsTrigger value="stations">Stations</TabsTrigger>
          {isAdmin && <TabsTrigger value="facilities">Facilities</TabsTrigger>}
        </TabsList>

        <TabsContent value="stations">
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex flex-wrap items-center gap-2">
                <SegmentedControl
                  value={filter}
                  onValueChange={(v) => {
                    setFilter(v as FilterKey);
                    if (v !== "pending") {
                      setBatchMode(false);
                      setRowSelection({});
                    }
                  }}
                >
                  {FILTERS.map(({ key, label }) => (
                    <SegmentedControlItem key={key} value={key}>
                      {label}
                      {stations && key !== "all" && (
                        <span className="ml-1.5 text-xs opacity-60">
                          {filterCounts[key] ?? 0}
                        </span>
                      )}
                    </SegmentedControlItem>
                  ))}
                </SegmentedControl>

                {/* Facility filter */}
                {facilities && facilities.length > 0 && (
                  <Select value={facilityFilter} onValueChange={setFacilityFilter}>
                    <SelectTrigger className="w-[160px] h-8 text-xs">
                      <SelectValue placeholder="All Facilities" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="all">All Facilities</SelectItem>
                      <SelectItem value="none">No Facility</SelectItem>
                      {facilities.map((f) => (
                        <SelectItem key={f.id} value={f.id}>
                          {f.name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </div>

              {showBatchOption && (
                <Button
                  variant={batchMode ? "highlight" : "outline"}
                  size="sm"
                  onClick={handleToggleBatch}
                >
                  <ListChecks className="size-4" />
                  {batchMode ? "Exit Batch" : "Batch Mode"}
                </Button>
              )}
            </div>

            {/* Batch Toolbar */}
            {batchMode && showBatchOption && selectedItems.length > 0 && (
              <StationBatchToolbar
                selectedItems={selectedItems}
                onComplete={handleBatchComplete}
              />
            )}

            <DataTable
              columns={columns}
              data={filtered}
              isLoading={isLoading}
              onRowClick={handleRowClick}
              filterColumn="name"
              filterPlaceholder="Search stations..."
              enableRowSelection={batchMode && showBatchOption}
              rowSelection={rowSelection}
              onRowSelectionChange={setRowSelection}
            />
          </div>

          <StationDetailPanel
            stationId={selectedId}
            open={panelOpen}
            onOpenChange={setPanelOpen}
          />
        </TabsContent>

        {isAdmin && (
          <TabsContent value="facilities">
            <FacilitiesTab />
          </TabsContent>
        )}
      </Tabs>

      <StationCreateDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
