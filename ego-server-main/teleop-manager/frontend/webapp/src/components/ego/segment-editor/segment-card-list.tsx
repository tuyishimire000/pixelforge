// Sidebar segment card list with thumbnails, timecodes, and edit controls.
// Uses ScrollArea for overflow and shows IN/OUT thumbnails from filmstrip.

import { useEffect, useRef, type RefObject } from "react";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Trash2 } from "lucide-react";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";
import type { FilmstripHandle } from "./filmstrip";

function formatTime(sec: number): string {
  if (!sec || sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const ms = Math.floor((sec % 1) * 10);
  return `${m}:${String(s).padStart(2, "0")}.${ms}`;
}

function formatDuration(sec: number): string {
  if (sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return m > 0 ? `${m}m ${s}s` : `${s}s`;
}

interface SegmentCardListProps {
  videoRef: RefObject<HTMLVideoElement | null>;
  filmstripRef: RefObject<FilmstripHandle | null>;
  datasetApproved: boolean;
  onExtract: () => void;
  extractPending: boolean;
}

export function SegmentCardList({
  videoRef,
  filmstripRef,
  datasetApproved,
  onExtract,
  extractPending,
}: SegmentCardListProps) {
  const segments = useSegmentEditorStore((s) => s.segments);
  const selectedIndex = useSegmentEditorStore((s) => s.selectedIndex);
  const setSelectedIndex = useSegmentEditorStore((s) => s.setSelectedIndex);
  const setHoveredIndex = useSegmentEditorStore((s) => s.setHoveredIndex);
  const snapStart = useSegmentEditorStore((s) => s.snapStart);
  const snapEnd = useSegmentEditorStore((s) => s.snapEnd);
  const deleteSelected = useSegmentEditorStore((s) => s.deleteSelected);

  // Scroll selected card into view
  const scrollRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (selectedIndex !== null) {
      const el = scrollRef.current?.querySelector(
        `[data-segment-index="${selectedIndex}"]`,
      );
      if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [selectedIndex]);

  const seekTo = (sec: number) => {
    const v = videoRef.current;
    if (v) {
      v.currentTime = Math.max(0, Math.min(sec, v.duration || 0));
      useSegmentEditorStore.getState().setCurrentTime(v.currentTime);
    }
  };

  const getNearestFrame = (time: number) =>
    filmstripRef.current?.getNearestFrame(time) ?? null;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium">
          Segments ({segments.length})
        </h3>
      </div>

      <ScrollArea className="max-h-[400px]">
        <div ref={scrollRef} className="space-y-2 pr-2">
          {segments.length === 0 && (
            <p className="text-sm text-muted-foreground py-4 text-center">
              No segments marked. Press <kbd className="px-1 py-0.5 bg-muted rounded text-[10px] font-mono">I</kbd> to
              mark start, <kbd className="px-1 py-0.5 bg-muted rounded text-[10px] font-mono">O</kbd> to mark end.
            </p>
          )}

          {segments.map((seg, i) => {
            const isSelected = selectedIndex === i;
            const inFrame = getNearestFrame(seg.start_sec);
            const outFrame = getNearestFrame(seg.end_sec);

            return (
              <div
                key={seg.id}
                data-segment-index={i}
                className={`rounded-lg border p-2.5 cursor-pointer transition-colors
                  ${isSelected ? "border-l-2 border-l-success bg-success/5 border-border" : "border-border hover:bg-muted/50"}
                `}
                onClick={() => {
                  setSelectedIndex(i);
                  seekTo(seg.start_sec);
                }}
                onMouseEnter={() => setHoveredIndex(i)}
                onMouseLeave={() => setHoveredIndex(null)}
              >
                {/* Header row */}
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-xs font-medium">
                    Segment {i + 1}
                  </span>
                  <Badge variant="inline" className="font-mono">
                    {formatDuration(seg.end_sec - seg.start_sec)}
                  </Badge>
                </div>

                {/* Thumbnails */}
                {(inFrame || outFrame) && (
                  <div className="flex gap-2 mb-1.5">
                    {inFrame && (
                      <div
                        className="flex-1 relative cursor-pointer"
                        onClick={(e) => {
                          e.stopPropagation();
                          seekTo(seg.start_sec);
                        }}
                      >
                        <img
                          src={inFrame.dataURL}
                          alt=""
                          className="w-full h-10 object-cover rounded"
                        />
                        <span className="absolute bottom-0 left-0 text-[9px] font-mono bg-black/70 text-white px-1 rounded-tr">
                          IN
                        </span>
                      </div>
                    )}
                    {outFrame && (
                      <div
                        className="flex-1 relative cursor-pointer"
                        onClick={(e) => {
                          e.stopPropagation();
                          seekTo(seg.end_sec);
                        }}
                      >
                        <img
                          src={outFrame.dataURL}
                          alt=""
                          className="w-full h-10 object-cover rounded"
                        />
                        <span className="absolute bottom-0 left-0 text-[9px] font-mono bg-black/70 text-white px-1 rounded-tr">
                          OUT
                        </span>
                      </div>
                    )}
                  </div>
                )}

                {/* Timecodes */}
                <div className="flex items-center gap-1 text-xs font-mono text-muted-foreground mb-1.5">
                  <span
                    className="cursor-pointer hover:text-foreground"
                    onClick={(e) => {
                      e.stopPropagation();
                      seekTo(seg.start_sec);
                    }}
                  >
                    {formatTime(seg.start_sec)}
                  </span>
                  <span>&rarr;</span>
                  <span
                    className="cursor-pointer hover:text-foreground"
                    onClick={(e) => {
                      e.stopPropagation();
                      seekTo(seg.end_sec);
                    }}
                  >
                    {formatTime(seg.end_sec)}
                  </span>
                </div>

                {/* Edit buttons */}
                <div className="flex items-center gap-1.5">
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedIndex(i);
                      if (videoRef.current) snapStart(videoRef.current.currentTime);
                    }}
                  >
                    Set In
                  </Button>
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedIndex(i);
                      if (videoRef.current) snapEnd(videoRef.current.currentTime);
                    }}
                  >
                    Set Out
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    className="ml-auto text-destructive hover:text-destructive"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedIndex(i);
                      // Need to delete after setting index in next tick
                      setTimeout(() => deleteSelected(), 0);
                    }}
                    title="Remove segment"
                  >
                    <Trash2 className="size-3" />
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      </ScrollArea>

      {/* Extract button */}
      <Button
        variant="highlight"
        onClick={onExtract}
        disabled={
          !datasetApproved || segments.length === 0 || extractPending
        }
        className="w-full"
        title={
          !datasetApproved
            ? "Approve the dataset first"
            : segments.length === 0
              ? "Mark at least one segment"
              : undefined
        }
      >
        {extractPending
          ? "Extracting..."
          : `Extract ${segments.length} segment${segments.length !== 1 ? "s" : ""}`}
      </Button>
    </div>
  );
}
