"use client";

import { useState } from "react";
import VideoPlayer from "./VideoPlayer";
import RerunViewer from "./RerunViewer";

interface SegmentViewerProps {
  segmentId: string;
  hasOverlay: boolean;
  hasRrd: boolean;
}

export default function SegmentViewer({
  segmentId,
  hasOverlay,
  hasRrd,
}: SegmentViewerProps) {
  const [mode, setMode] = useState<"video" | "3d">(hasOverlay ? "video" : "3d");

  return (
    <div>
      {/* Toggle */}
      <div className="flex rounded-lg border border-border overflow-hidden w-fit mb-3">
        {hasOverlay && (
          <button
            onClick={() => setMode("video")}
            className={`px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
              mode === "video"
                ? "bg-foreground text-background"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            Video
          </button>
        )}
        {hasRrd && (
          <button
            onClick={() => setMode("3d")}
            className={`px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${hasOverlay ? "border-l border-border " : ""}${
              mode === "3d"
                ? "bg-foreground text-background"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            3D
          </button>
        )}
      </div>

      {/* Content */}
      {mode === "video" && hasOverlay ? (
        <VideoPlayer segmentId={segmentId} />
      ) : hasRrd ? (
        <RerunViewer segmentId={segmentId} />
      ) : (
        <div className="aspect-video bg-surface rounded-lg flex items-center justify-center">
          <p className="text-sm text-muted-foreground">No visualization available</p>
        </div>
      )}
    </div>
  );
}
