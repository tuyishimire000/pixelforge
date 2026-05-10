// Upload monitoring page: two-level view with station summary cards and drill-down detail table.

import { useState, useMemo } from "react";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";
import {
  Breadcrumb,
  BreadcrumbList,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbSeparator,
  BreadcrumbPage,
} from "@/components/ui/breadcrumb";
import { StationUploadCards } from "@/components/uploads/station-upload-cards";
import { UploadDetailTable } from "@/components/uploads/upload-detail-table";
import { useStations } from "@/lib/api/stations";
// ---- Status filter options ----

const STATUS_FILTERS: { label: string; value: string }[] = [
  { label: "All", value: "all" },
  { label: "Pending", value: "pending" },
  { label: "Uploading", value: "uploading" },
  { label: "Completed", value: "completed" },
  { label: "Verified", value: "verified" },
  { label: "Failed", value: "failed" },
];

// ---- Page Component ----

export function UploadsPage() {
  const [selectedStationId, setSelectedStationId] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const { data: stations } = useStations();

  const stationName = useMemo(() => {
    if (!selectedStationId || !stations) return null;
    const station = stations.find((s) => s.id === selectedStationId);
    return station?.name ?? selectedStationId.slice(0, 8);
  }, [selectedStationId, stations]);

  function handleBack() {
    setSelectedStationId(null);
    setStatusFilter("all");
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        {selectedStationId ? (
          <div className="space-y-2">
            <Breadcrumb>
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink
                    className="cursor-pointer"
                    onClick={handleBack}
                  >
                    Uploads
                  </BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbPage>{stationName}</BreadcrumbPage>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
            <div className="flex items-center gap-3">
              <Button variant="ghost" size="icon-sm" onClick={handleBack}>
                <ArrowLeft className="size-4" />
              </Button>
              <div>
                <h1 className="text-2xl font-serif font-bold">{stationName}</h1>
                <p className="text-muted-foreground mt-1">
                  Upload details for this station.
                </p>
              </div>
            </div>
          </div>
        ) : (
          <div>
            <h1 className="text-2xl font-serif font-bold">Uploads</h1>
            <p className="text-muted-foreground mt-1">
              Monitor upload status across all stations.
            </p>
          </div>
        )}
      </div>

      {/* Status filter (detail view only) */}
      {selectedStationId && (
        <SegmentedControl value={statusFilter} onValueChange={setStatusFilter}>
          {STATUS_FILTERS.map((filter) => (
            <SegmentedControlItem key={filter.value} value={filter.value}>
              {filter.label}
            </SegmentedControlItem>
          ))}
        </SegmentedControl>
      )}

      {/* Content */}
      {selectedStationId ? (
        <UploadDetailTable
          stationId={selectedStationId}
          statusFilter={statusFilter}
        />
      ) : (
        <StationUploadCards onSelectStation={setSelectedStationId} />
      )}
    </div>
  );
}
