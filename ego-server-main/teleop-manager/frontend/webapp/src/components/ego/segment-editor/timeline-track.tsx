// Thin segment bar showing all segments on a full-duration timeline.
// Segments are absolute-positioned colored bars; playhead is a vertical line.

import { useSegmentEditorStore } from "@/stores/segment-editor-store";
import type { RefObject } from "react";

function formatTime(sec: number): string {
  if (!sec || sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

interface TimelineTrackProps {
  videoRef: RefObject<HTMLVideoElement | null>;
}

export function TimelineTrack({ videoRef }: TimelineTrackProps) {
  const segments = useSegmentEditorStore((s) => s.segments);
  const currentTime = useSegmentEditorStore((s) => s.currentTime);
  const duration = useSegmentEditorStore((s) => s.duration);
  const markStart = useSegmentEditorStore((s) => s.markStart);
  const selectedIndex = useSegmentEditorStore((s) => s.selectedIndex);
  const hoveredIndex = useSegmentEditorStore((s) => s.hoveredIndex);
  const setSelectedIndex = useSegmentEditorStore((s) => s.setSelectedIndex);
  const setHoveredIndex = useSegmentEditorStore((s) => s.setHoveredIndex);

  const progressPct = duration > 0 ? `${(currentTime / duration) * 100}%` : "0%";

  return (
    <div>
      <div
        className="relative h-6 bg-muted/50 rounded-sm cursor-pointer"
        onClick={() => setSelectedIndex(null)}
      >
        {/* Playhead */}
        <div
          className="absolute top-0 bottom-0 w-px bg-foreground z-10"
          style={{ left: progressPct }}
        />

        {/* Segments */}
        {segments.map((seg, i) => {
          const left =
            duration > 0 ? `${(seg.start_sec / duration) * 100}%` : "0%";
          const width =
            duration > 0
              ? `${((seg.end_sec - seg.start_sec) / duration) * 100}%`
              : "0%";
          const isSelected = selectedIndex === i;
          const isHovered = hoveredIndex === i;

          return (
            <div
              key={seg.id}
              className={`absolute top-0 bottom-0 rounded-sm transition-colors
                ${isSelected ? "bg-success/55 ring-2 ring-success" : isHovered ? "bg-success/45" : "bg-success/35"}
              `}
              style={{ left, width }}
              onClick={(e) => {
                e.stopPropagation();
                setSelectedIndex(i);
                if (videoRef.current) {
                  videoRef.current.currentTime = seg.start_sec;
                }
              }}
              onMouseEnter={() => setHoveredIndex(i)}
              onMouseLeave={() => setHoveredIndex(null)}
              title={`Segment ${i + 1}: ${formatTime(seg.start_sec)} → ${formatTime(seg.end_sec)}`}
            />
          );
        })}

        {/* Pending mark */}
        {markStart !== null && duration > 0 && (
          <div
            className="absolute top-0 bottom-0 border border-dashed border-warning bg-warning/10"
            style={{
              left: `${(markStart / duration) * 100}%`,
              width: `${(Math.max(0, currentTime - markStart) / duration) * 100}%`,
            }}
          />
        )}
      </div>

      {/* Time labels */}
      <div className="flex justify-between text-[10px] text-muted-foreground font-mono mt-0.5 px-0.5">
        <span>0:00</span>
        <span>{formatTime(duration / 2)}</span>
        <span>{formatTime(duration)}</span>
      </div>
    </div>
  );
}
