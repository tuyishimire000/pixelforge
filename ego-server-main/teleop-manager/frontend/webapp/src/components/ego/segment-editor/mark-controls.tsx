// I/O mark buttons and shortcuts overlay toggle.

import type { RefObject } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";

function formatTime(sec: number): string {
  if (!sec || sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const ms = Math.floor((sec % 1) * 10);
  return `${m}:${String(s).padStart(2, "0")}.${ms}`;
}

interface MarkControlsProps {
  videoRef: RefObject<HTMLVideoElement | null>;
  onToggleShortcuts: () => void;
}

export function MarkControls({ videoRef, onToggleShortcuts }: MarkControlsProps) {
  const markStart = useSegmentEditorStore((s) => s.markStart);
  const setMarkStart = useSegmentEditorStore((s) => s.setMarkStart);
  const commitMark = useSegmentEditorStore((s) => s.commitMark);

  return (
    <div className="flex items-center gap-2">
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          if (videoRef.current) setMarkStart(videoRef.current.currentTime);
        }}
      >
        Mark In [I]
      </Button>

      {markStart !== null && (
        <Badge variant="inline" className="text-warning border border-warning font-mono">
          IN: {formatTime(markStart)}
        </Badge>
      )}

      <Button
        variant="outline"
        size="sm"
        onClick={() => commitMark(videoRef.current?.currentTime)}
        disabled={markStart === null}
      >
        Mark Out [O]
      </Button>

      <div className="ml-auto">
        <Button
          variant="outline"
          size="sm"
          onClick={onToggleShortcuts}
          title="Keyboard shortcuts (?)"
        >
          <kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">?</kbd>
          Shortcuts
        </Button>
      </div>
    </div>
  );
}
