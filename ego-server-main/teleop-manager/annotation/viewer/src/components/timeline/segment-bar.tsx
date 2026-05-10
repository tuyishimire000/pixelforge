// Main timeline segment bar: renders colored segments proportional to their
// frame ranges, a playhead overlay, and supports click-to-seek and zoom presets.
// Implements boundary drag with pointer capture for frame-level precision.

import { useCallback, useRef, useMemo } from "react";
import { useTimelineStore } from "@/stores/timeline-store";
import type { VocabularyLabel } from "@/lib/types";
import { hashColor } from "@/lib/color-utils";
import { SegmentBlock } from "./segment-block";
import { Playhead } from "./playhead";

export interface SegmentBarProps {
  /** Vocabulary labels for color mapping. */
  labels: VocabularyLabel[];
  /** Callback when user clicks on the bar to seek to a frame. */
  onSeekToFrame?: (frame: number) => void;
}

export function SegmentBar({ labels, onSeekToFrame }: SegmentBarProps) {
  const segments = useTimelineStore((s) => s.segments);
  const totalFrames = useTimelineStore((s) => s.totalFrames);
  const fps = useTimelineStore((s) => s.fps);
  const selectedSegmentId = useTimelineStore((s) => s.selectedSegmentId);
  const zoomPreset = useTimelineStore((s) => s.zoomPreset);
  const selectSegment = useTimelineStore((s) => s.selectSegment);
  const setPlayheadFrame = useTimelineStore((s) => s.setPlayheadFrame);

  const outerRef = useRef<HTMLDivElement>(null);
  const innerRef = useRef<HTMLDivElement>(null);

  // Build label -> color map from vocabulary
  const labelColorMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const label of labels) {
      map.set(label.id, label.color || "#bab0ac");
      // Also map by name for fallback matching
      map.set(label.name, label.color || "#bab0ac");
    }
    return map;
  }, [labels]);

  // Zoom multiplier: how wide the inner container should be relative to the outer
  const zoomMultiplier = useMemo(() => {
    if (zoomPreset === "fit" || totalFrames === 0 || fps === 0) return 1;
    const totalDuration = totalFrames / fps;
    const presetSeconds =
      zoomPreset === "10s" ? 10 : zoomPreset === "30s" ? 30 : 60;
    return Math.max(1, totalDuration / presetSeconds);
  }, [zoomPreset, totalFrames, fps]);

  // Click-to-seek: calculate frame from click position
  const handleBarClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (totalFrames <= 0) return;
      const inner = e.currentTarget;
      const rect = inner.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const pct = x / rect.width;
      const frame = Math.round(pct * totalFrames);
      const clamped = Math.max(0, Math.min(frame, totalFrames - 1));
      setPlayheadFrame(clamped);
      onSeekToFrame?.(clamped);
    },
    [totalFrames, setPlayheadFrame, onSeekToFrame],
  );

  const handleSegmentSeek = useCallback(
    (frame: number) => {
      if (totalFrames <= 0) return;
      const clamped = Math.max(0, Math.min(frame, totalFrames - 1));
      setPlayheadFrame(clamped);
      onSeekToFrame?.(clamped);
    },
    [totalFrames, setPlayheadFrame, onSeekToFrame],
  );

  // Boundary drag with pointer capture for frame-level precision.
  // Uses setPointerCapture for smooth dragging even outside the element.
  const handleDragStart = useCallback(
    (segmentId: string, edge: "start" | "end", e: React.PointerEvent) => {
      const target = e.target as HTMLElement;
      target.setPointerCapture(e.pointerId);

      const inner = innerRef.current;
      if (!inner) return;

      const store = useTimelineStore.getState();
      const { totalFrames: tf, segments: segs } = store;
      if (tf <= 0) return;

      // Find constraints: don't allow dragging past neighboring segments
      const segIdx = segs.findIndex((s) => s.id === segmentId);
      if (segIdx === -1) return;

      const minFrame =
        edge === "start"
          ? segIdx > 0
            ? segs[segIdx - 1]!.start_frame + 1
            : 0
          : segs[segIdx]!.start_frame + 1;

      const maxFrame =
        edge === "end"
          ? segIdx < segs.length - 1
            ? segs[segIdx + 1]!.end_frame - 1
            : tf - 1
          : segs[segIdx]!.end_frame - 1;

      function onMove(moveEvent: PointerEvent) {
        const scrollContainer = innerRef.current;
        if (!scrollContainer) return;
        const barRect = scrollContainer.getBoundingClientRect();
        const x = moveEvent.clientX - barRect.left;
        // Account for zoom: use the inner scrollable container width
        const fraction = Math.max(
          0,
          Math.min(1, x / barRect.width),
        );
        const rawFrame = Math.round(fraction * tf);
        const frame = Math.max(minFrame, Math.min(maxFrame, rawFrame));
        useTimelineStore.getState().dragBoundary(segmentId, edge, frame);
      }

      function onUp() {
        target.releasePointerCapture(e.pointerId);
        target.removeEventListener("pointermove", onMove);
        target.removeEventListener("pointerup", onUp);
      }

      target.addEventListener("pointermove", onMove);
      target.addEventListener("pointerup", onUp);
    },
    [],
  );

  return (
    <div
      ref={outerRef}
      className="h-full overflow-x-auto overflow-y-hidden scrollbar-thin scrollbar-thumb-border flex flex-col"
    >
      <div
        ref={innerRef}
        className="flex-1 min-h-12 bg-muted/20 rounded-xl border border-border/60 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] relative cursor-crosshair"
        style={{
          width: zoomMultiplier === 1 ? "100%" : `${zoomMultiplier * 100}%`,
          minWidth: "100%",
        }}
        onClick={handleBarClick}
      >
        {/* Segments */}
        {segments.map((seg) => (
          <SegmentBlock
            key={seg.id}
            segment={seg}
            totalFrames={totalFrames}
            labelColor={
              labelColorMap.get(seg.label) ||
              labelColorMap.get(seg.label_text) ||
              hashColor(seg.label_text || seg.label)
            }
            isSelected={seg.id === selectedSegmentId}
            onSelect={selectSegment}
            onSeekToFrame={handleSegmentSeek}
            onDragStart={handleDragStart}
          />
        ))}

        {/* Playhead overlay */}
        <Playhead />
      </div>
    </div>
  );
}
