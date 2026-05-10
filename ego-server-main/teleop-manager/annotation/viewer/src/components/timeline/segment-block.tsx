// Individual colored segment block rendered within the timeline segment bar.
// Shows label text, confidence-modulated opacity, selection ring, low-consensus
// indicator, and drag handle affordances.

import { cn } from "@/lib/utils";
import type { EditorSegment } from "@/stores/timeline-store";

export interface SegmentBlockProps {
  segment: EditorSegment;
  totalFrames: number;
  labelColor: string;
  isSelected: boolean;
  onSelect: (id: string) => void;
  onSeekToFrame?: (frame: number) => void;
  /** Drag handle start -- wired in Plan 03-03. */
  onDragStart?: (
    segmentId: string,
    edge: "start" | "end",
    e: React.PointerEvent,
  ) => void;
}

/** True if segment needs low-consensus treatment (needs_review flag from ensemble). */
function isLowConsensus(segment: EditorSegment): boolean {
  return segment.needs_review;
}

export function SegmentBlock({
  segment,
  totalFrames,
  labelColor,
  isSelected,
  onSelect,
  onSeekToFrame,
  onDragStart,
}: SegmentBlockProps) {
  const leftPct = (segment.start_frame / totalFrames) * 100;
  const widthPct =
    ((segment.end_frame - segment.start_frame + 1) / totalFrames) * 100;

  // Confidence-modulated opacity: low confidence appears washed out
  const opacity = Math.max(0.35, segment.confidence ?? 0.8);

  const showLabel = widthPct > 3;
  const lowConsensus = isLowConsensus(segment);

  return (
    <div
      role="button"
      tabIndex={0}
      className={cn(
        "group absolute top-0 bottom-0 cursor-pointer transition-shadow rounded-[6px]",
        isSelected && "ring-2 ring-primary/70 shadow-[0_0_0_2px_rgba(0,0,0,0.06)] z-10",
      )}
      style={{
        left: `${leftPct}%`,
        width: `${widthPct}%`,
      }}
      onClick={(e) => {
        e.stopPropagation();
        onSelect(segment.id);
        if (onSeekToFrame && totalFrames > 0) {
          const rect = e.currentTarget.getBoundingClientRect();
          const x = e.clientX - rect.left;
          const pctInSegment = rect.width > 0 ? x / rect.width : 0;
          const frameSpan = segment.end_frame - segment.start_frame;
          const frameInSegment = Math.round(
            segment.start_frame + frameSpan * Math.max(0, Math.min(1, pctInSegment)),
          );
          const clamped = Math.max(0, Math.min(frameInSegment, totalFrames - 1));
          onSeekToFrame(clamped);
        }
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect(segment.id);
        }
      }}
    >
      {/* Colored fill with confidence opacity */}
      <div
        className="absolute inset-0 rounded-[6px] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.22)]"
        style={{ backgroundColor: labelColor, opacity }}
      />

      {/* Low-consensus diagonal hatch overlay */}
      {lowConsensus && (
        <div
          className="absolute inset-0 rounded-[6px] opacity-15 pointer-events-none"
          style={{
            backgroundImage:
              "repeating-linear-gradient(45deg, transparent, transparent 4px, currentColor 4px, currentColor 6px)",
            color: "var(--warning)",
          }}
        />
      )}

      {/* Low-consensus warning dot */}
      {lowConsensus && (
        <div className="absolute -top-1.5 left-1/2 -translate-x-1/2 size-2.5 rounded-full bg-warning border border-background/80 z-20 shadow-sm" />
      )}

      {/* Label text (only for wide enough segments) */}
      {showLabel && (
        <div className="absolute inset-0 flex items-center px-1.5 pointer-events-none">
          <span className="text-[10px] font-semibold text-white/95 truncate drop-shadow-[0_1px_1px_rgba(0,0,0,0.4)]">
            {segment.label_text}
          </span>
        </div>
      )}

      {/* Left drag handle */}
      <div
        className="absolute left-0 top-0 w-2 h-full cursor-col-resize opacity-0 group-hover:opacity-100 bg-white/50 rounded-l-[6px] transition-opacity"
        onPointerDown={(e) => {
          e.stopPropagation();
          onDragStart?.(segment.id, "start", e);
        }}
      />

      {/* Right drag handle */}
      <div
        className="absolute right-0 top-0 w-2 h-full cursor-col-resize opacity-0 group-hover:opacity-100 bg-white/50 rounded-r-[6px] transition-opacity"
        onPointerDown={(e) => {
          e.stopPropagation();
          onDragStart?.(segment.id, "end", e);
        }}
      />
    </div>
  );
}
