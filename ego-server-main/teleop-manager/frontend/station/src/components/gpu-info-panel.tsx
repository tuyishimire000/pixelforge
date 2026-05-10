/**
 * GPU info panel for the station sidebar.
 *
 * Shows static GPU info (name, VRAM, CUDA/driver version) and live stats
 * (utilization %, VRAM usage, temperature) with color-coded progress bars.
 * Polls live stats every 2 seconds via the useGpuInfo hook.
 *
 * On systems without an NVIDIA GPU, shows "No NVIDIA GPU detected" in
 * muted text.
 */

import { Cpu } from "lucide-react";
import { useGpuInfo } from "@/hooks/useGpuInfo";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function getUtilColor(percent: number): string {
  if (percent > 80) return "bg-destructive";
  if (percent > 50) return "bg-yellow-500";
  return "bg-emerald-500";
}

function getTempColor(tempC: number): string {
  if (tempC > 80) return "text-destructive";
  if (tempC > 60) return "text-yellow-500";
  return "text-emerald-500";
}

function formatMb(mb: number): string {
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)} GB`;
  return `${mb.toLocaleString()} MB`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function GpuInfoPanel() {
  const { gpuInfo, liveStats, isLoading } = useGpuInfo(true);

  return (
    <div className="backdrop-blur-sm bg-card rounded-lg border border-border p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center gap-2">
        <Cpu className="size-4 text-muted-foreground" />
        <span className="text-sm font-medium">GPU</span>
      </div>

      {isLoading ? (
        <p className="text-xs text-muted-foreground">Detecting GPU...</p>
      ) : !gpuInfo?.available ? (
        <p className="text-xs text-muted-foreground">No NVIDIA GPU detected</p>
      ) : (
        <>
          {/* Static info */}
          <div className="space-y-1">
            <p className="text-xs font-mono text-foreground truncate" title={gpuInfo.name}>
              {gpuInfo.name}
            </p>
            <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
              <span>VRAM: {formatMb(gpuInfo.vram_total_mb)}</span>
              <span>CUDA: {gpuInfo.cuda_version}</span>
              <span>Driver: {gpuInfo.driver_version}</span>
            </div>
          </div>

          {/* Live stats */}
          {liveStats && (
            <div className="space-y-2 pt-1">
              {/* GPU utilization bar */}
              <div className="space-y-1">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-muted-foreground">GPU</span>
                  <span className="font-mono text-foreground">{liveStats.utilization_gpu_pct}%</span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                  <div
                    className={cn(
                      "h-full rounded-full transition-all duration-500",
                      getUtilColor(liveStats.utilization_gpu_pct),
                    )}
                    style={{ width: `${Math.min(liveStats.utilization_gpu_pct, 100)}%` }}
                  />
                </div>
              </div>

              {/* VRAM usage bar */}
              <div className="space-y-1">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-muted-foreground">VRAM</span>
                  <span className="font-mono text-foreground">
                    {formatMb(liveStats.vram_used_mb)} / {formatMb(gpuInfo.vram_total_mb)}
                    {" "}
                    ({gpuInfo.vram_total_mb > 0
                      ? Math.round((liveStats.vram_used_mb / gpuInfo.vram_total_mb) * 100)
                      : 0}%)
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                  <div
                    className={cn(
                      "h-full rounded-full transition-all duration-500",
                      getUtilColor(
                        gpuInfo.vram_total_mb > 0
                          ? (liveStats.vram_used_mb / gpuInfo.vram_total_mb) * 100
                          : 0,
                      ),
                    )}
                    style={{
                      width: `${Math.min(
                        gpuInfo.vram_total_mb > 0
                          ? (liveStats.vram_used_mb / gpuInfo.vram_total_mb) * 100
                          : 0,
                        100,
                      )}%`,
                    }}
                  />
                </div>
              </div>

              {/* Temperature */}
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-muted-foreground">Temperature</span>
                <span className={cn("font-mono", getTempColor(liveStats.temperature_c))}>
                  {liveStats.temperature_c} C
                </span>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
