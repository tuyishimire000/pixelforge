// Timeline toolbar: zoom presets, segment manipulation actions (split/merge/delete),
// time display, undo/redo, playback speed, and keyboard shortcuts reference.

import { useState, useCallback, useSyncExternalStore } from "react";
import { Button } from "@/components/ui/button";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";
import {
  Tooltip,
  TooltipTrigger,
  TooltipContent,
} from "@/components/ui/tooltip";
import { useTimelineStore, type ZoomPreset } from "@/stores/timeline-store";
import {
  Scissors,
  Merge,
  Trash2,
  Undo2,
  Redo2,
  HelpCircle,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { ShortcutsOverlay } from "./shortcuts-overlay";

// ---- Speed cycling ----

const EDITOR_SPEEDS = [0.25, 0.5, 1, 2] as const;

function nextEditorSpeed(current: number): number {
  const idx = EDITOR_SPEEDS.indexOf(
    current as (typeof EDITOR_SPEEDS)[number],
  );
  if (idx === -1) return 1;
  return EDITOR_SPEEDS[(idx + 1) % EDITOR_SPEEDS.length]!;
}

// ---- Time formatting ----

function formatTimeCode(seconds: number): string {
  if (!isFinite(seconds) || seconds < 0) return "00:00.000";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  const ms = Math.floor((seconds % 1) * 1000);
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}.${ms.toString().padStart(3, "0")}`;
}

// ---- Zoom presets ----

const ZOOM_PRESETS: { label: string; value: ZoomPreset }[] = [
  { label: "Fit all", value: "fit" },
  { label: "10s", value: "10s" },
  { label: "30s", value: "30s" },
  { label: "1min", value: "1min" },
];

// ---- Temporal (undo/redo) state hook ----

/** Subscribe to Zundo temporal state reactively via useSyncExternalStore. */
function useTemporalState() {
  const temporal = useTimelineStore.temporal;
  const canUndo = useSyncExternalStore(
    (cb) => temporal.subscribe(cb),
    () => temporal.getState().pastStates.length > 0,
  );
  const canRedo = useSyncExternalStore(
    (cb) => temporal.subscribe(cb),
    () => temporal.getState().futureStates.length > 0,
  );
  return { canUndo, canRedo };
}

// ---- Props ----

export interface TimelineToolbarProps {
  /** Current playback speed from the video player. */
  currentSpeed: number;
  /** Callback when user clicks to cycle speed. */
  onSpeedChange: (speed: number) => void;
  /** Callback to pause the video player before segment operations. */
  onPause?: () => void;
}

export function TimelineToolbar({
  currentSpeed,
  onSpeedChange,
  onPause,
}: TimelineToolbarProps) {
  const playheadFrame = useTimelineStore((s) => s.playheadFrame);
  const fps = useTimelineStore((s) => s.fps);
  const zoomPreset = useTimelineStore((s) => s.zoomPreset);
  const setZoom = useTimelineStore((s) => s.setZoom);
  const segments = useTimelineStore((s) => s.segments);
  const selectedSegmentId = useTimelineStore((s) => s.selectedSegmentId);

  const [showShortcuts, setShowShortcuts] = useState(false);

  const { canUndo, canRedo } = useTemporalState();

  const currentTimeSec = fps > 0 ? playheadFrame / fps : 0;

  // ---- Action state ----

  const hasSegmentAtPlayhead = segments.some(
    (s) => s.start_frame <= playheadFrame && playheadFrame <= s.end_frame,
  );
  const selectedIdx = segments.findIndex((s) => s.id === selectedSegmentId);
  const canSplit = hasSegmentAtPlayhead;
  const canMerge = selectedIdx >= 0 && selectedIdx < segments.length - 1;
  const canDelete = selectedIdx >= 0 && segments.length > 1;

  // ---- Action callbacks ----

  const handleSplit = useCallback(() => {
    onPause?.();
    useTimelineStore.getState().splitAtPlayhead();
  }, [onPause]);

  const handleMerge = useCallback(() => {
    onPause?.();
    useTimelineStore.getState().mergeSelected();
  }, [onPause]);

  const handleDelete = useCallback(() => {
    onPause?.();
    useTimelineStore.getState().deleteSelected();
  }, [onPause]);

  const handleUndo = useCallback(() => {
    useTimelineStore.temporal.getState().undo();
  }, []);

  const handleRedo = useCallback(() => {
    useTimelineStore.temporal.getState().redo();
  }, []);

  const cycleSpeed = useCallback(() => {
    onSpeedChange(nextEditorSpeed(currentSpeed));
  }, [currentSpeed, onSpeedChange]);

  return (
    <div className="bg-card/30 backdrop-blur-[var(--glass-blur)] border-b border-border px-3 py-1.5 flex items-center gap-3">
      {/* Left: Zoom presets */}
      <SegmentedControl value={zoomPreset} onValueChange={(v) => setZoom(v as ZoomPreset)} className="h-7">
        {ZOOM_PRESETS.map((preset) => (
          <SegmentedControlItem key={preset.value} value={preset.value} className="px-2 text-[11px]">
            {preset.label}
          </SegmentedControlItem>
        ))}
      </SegmentedControl>

      {/* Separator */}
      <div className="w-px h-4 bg-border" />

      {/* Middle: Segment actions */}
      <div className="flex items-center gap-0.5">
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 w-6 p-0"
              disabled={!canSplit}
              onClick={handleSplit}
              aria-label="Split at playhead"
            >
              <Scissors className="size-3.5" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Split at playhead (S)</TooltipContent>
        </Tooltip>

        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 w-6 p-0"
              disabled={!canMerge}
              onClick={handleMerge}
              aria-label="Merge with next"
            >
              <Merge className="size-3.5" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Merge with next (M)</TooltipContent>
        </Tooltip>

        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className={cn(
                "h-6 w-6 p-0",
                canDelete && "text-destructive hover:text-destructive",
              )}
              disabled={!canDelete}
              onClick={handleDelete}
              aria-label="Delete segment"
            >
              <Trash2 className="size-3.5" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Delete segment (Del)</TooltipContent>
        </Tooltip>
      </div>

      {/* Center: Time display */}
      <div className="flex-1 flex items-center justify-center gap-2">
        <span className="font-mono text-[12px] text-muted-foreground tabular-nums">
          {formatTimeCode(currentTimeSec)}
        </span>
        <span className="text-[10px] text-muted-foreground/60">|</span>
        <span className="font-mono text-[12px] text-foreground tabular-nums">
          F{playheadFrame}
        </span>
      </div>

      {/* Right: Undo/redo, speed, shortcuts help */}
      <div className="flex items-center gap-0.5">
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 w-6 p-0"
              disabled={!canUndo}
              onClick={handleUndo}
              aria-label="Undo"
            >
              <Undo2 className="size-3.5" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Undo (Ctrl+Z)</TooltipContent>
        </Tooltip>

        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 w-6 p-0"
              disabled={!canRedo}
              onClick={handleRedo}
              aria-label="Redo"
            >
              <Redo2 className="size-3.5" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Redo (Ctrl+Shift+Z)</TooltipContent>
        </Tooltip>
      </div>

      <div className="w-px h-4 bg-border" />

      <div className="flex items-center gap-1.5">
        <Button
          variant="ghost"
          size="sm"
          className={cn(
            "h-6 text-[11px] px-2 tabular-nums font-mono",
            currentSpeed !== 1 && "text-highlight font-semibold",
          )}
          onClick={cycleSpeed}
        >
          {currentSpeed}x
        </Button>

        <div className="relative">
          <Button
            variant="ghost"
            size="sm"
            className="h-6 w-6 p-0"
            onClick={() => setShowShortcuts(!showShortcuts)}
            aria-label="Keyboard shortcuts"
          >
            <HelpCircle className="size-3.5" />
          </Button>

          {showShortcuts && (
            <ShortcutsOverlay onClose={() => setShowShortcuts(false)} />
          )}
        </div>
      </div>
    </div>
  );
}
