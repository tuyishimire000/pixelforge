import { Cpu } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Tooltip,
  TooltipTrigger,
  TooltipContent,
  TooltipProvider,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

interface GpuBadgeProps {
  gpuInfo: Record<string, unknown> | null;
  requiredVram?: number | null;
  className?: string;
}

/**
 * Check whether a station's GPU meets the VRAM requirement for a model.
 *
 * - No requirement (`requiredVram` is null/undefined/0) -> always compatible.
 * - No GPU (`gpuInfo` is null or `available` is false) -> incompatible.
 * - Otherwise compare `vram_total_mb` against `requiredVram`.
 */
export function isStationGpuCompatible(
  gpuInfo: Record<string, unknown> | null,
  requiredVram: number | null,
): boolean {
  if (!requiredVram) return true;
  if (!gpuInfo || !gpuInfo.available) return false;
  return (gpuInfo.vram_total_mb as number) >= requiredVram;
}

/**
 * Shorten a full GPU name for inline display.
 * e.g. "NVIDIA GeForce RTX 4090" -> "RTX 4090"
 */
function shortenGpuName(name: string): string {
  // Strip common prefixes
  return name
    .replace(/^NVIDIA\s+/i, "")
    .replace(/^GeForce\s+/i, "")
    .replace(/^Tesla\s+/i, "Tesla ")
    .replace(/^Quadro\s+/i, "Quadro ")
    .trim();
}

function formatVram(mb: number): string {
  if (mb >= 1024) {
    const gb = mb / 1024;
    return Number.isInteger(gb) ? `${gb}GB` : `${gb.toFixed(1)}GB`;
  }
  return `${mb}MB`;
}

/**
 * Inline GPU badge showing GPU icon + name + VRAM.
 *
 * Renders nothing when no GPU is available (invisible per user decision).
 * When `requiredVram` is provided and the station VRAM is insufficient,
 * the badge switches to a destructive style with a tooltip explaining the gap.
 */
export function GpuBadge({ gpuInfo, requiredVram, className }: GpuBadgeProps) {
  if (!gpuInfo || !gpuInfo.available) return null;

  const name = shortenGpuName(gpuInfo.name as string);
  const vramMb = gpuInfo.vram_total_mb as number;
  const compatible = isStationGpuCompatible(gpuInfo, requiredVram ?? null);

  const badge = (
    <Badge
      variant="chip"
      className={cn(
        "gap-1",
        !compatible && "bg-red-500/15 text-red-600",
        className,
      )}
    >
      <Cpu className="size-3 shrink-0" />
      <span className="truncate">{name}</span>
      <span className="text-muted-foreground">{formatVram(vramMb)}</span>
    </Badge>
  );

  if (!compatible && requiredVram) {
    return (
      <TooltipProvider>
        <Tooltip>
          <TooltipTrigger asChild>{badge}</TooltipTrigger>
          <TooltipContent>
            Insufficient VRAM: {vramMb.toLocaleString()}MB available,{" "}
            {requiredVram.toLocaleString()}MB required
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
    );
  }

  return badge;
}
