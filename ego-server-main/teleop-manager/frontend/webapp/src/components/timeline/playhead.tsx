// Playhead indicator: a vertical line overlay on the segment bar that tracks
// the current video playback position. Reads playheadFrame and totalFrames from
// the timeline store with fine-grained selectors.

import { useTimelineStore } from "@/stores/timeline-store";

export function Playhead() {
  const playheadFrame = useTimelineStore((s) => s.playheadFrame);
  const totalFrames = useTimelineStore((s) => s.totalFrames);

  if (totalFrames <= 0) return null;

  const leftPct = (playheadFrame / totalFrames) * 100;

  return (
    <div
      className="absolute top-0 bottom-0 pointer-events-none z-30"
      style={{ left: `${leftPct}%` }}
    >
      {/* Triangular marker at top */}
      <div
        className="absolute -top-1 left-1/2 -translate-x-1/2"
        style={{
          width: 0,
          height: 0,
          borderLeft: "4px solid transparent",
          borderRight: "4px solid transparent",
          borderTop: "5px solid var(--highlight)",
        }}
      />
      {/* Vertical line */}
      <div className="w-px h-full bg-highlight" />
    </div>
  );
}
