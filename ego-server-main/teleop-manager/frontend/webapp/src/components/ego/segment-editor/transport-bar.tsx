// Playback transport controls: speed, skip, frame step, play/pause, time display.

import type { RefObject } from "react";
import {
  SkipBack,
  SkipForward,
  Play,
  Pause,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";

const FRAME_DURATION = 1 / 30;

function formatTime(sec: number): string {
  if (!sec || sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const ms = Math.floor((sec % 1) * 10);
  return `${m}:${String(s).padStart(2, "0")}.${ms}`;
}

interface TransportBarProps {
  videoRef: RefObject<HTMLVideoElement | null>;
}

export function TransportBar({ videoRef }: TransportBarProps) {
  const currentTime = useSegmentEditorStore((s) => s.currentTime);
  const duration = useSegmentEditorStore((s) => s.duration);
  const isPlaying = useSegmentEditorStore((s) => s.isPlaying);
  const speed = useSegmentEditorStore((s) => s.speed);
  const cycleSpeed = useSegmentEditorStore((s) => s.cycleSpeed);
  const setCurrentTime = useSegmentEditorStore((s) => s.setCurrentTime);

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) v.play();
    else v.pause();
  };

  const stepFrame = (dir: -1 | 1) => {
    const v = videoRef.current;
    if (!v) return;
    if (!v.paused) v.pause();
    v.currentTime = Math.max(
      0,
      Math.min(v.currentTime + dir * FRAME_DURATION, v.duration || 0),
    );
    setCurrentTime(v.currentTime);
  };

  const seekTo = (sec: number) => {
    const v = videoRef.current;
    if (!v) return;
    v.currentTime = Math.max(0, Math.min(sec, v.duration || 0));
    setCurrentTime(v.currentTime);
  };

  const handleCycleSpeed = () => {
    cycleSpeed();
    const v = videoRef.current;
    if (v) {
      const newSpeed = useSegmentEditorStore.getState().speed;
      v.playbackRate = newSpeed;
    }
  };

  return (
    <div className="flex items-center justify-center gap-1">
      <Button
        variant="ghost"
        size="xs"
        onClick={handleCycleSpeed}
        title="Cycle playback speed"
        className="font-mono text-xs min-w-[40px]"
      >
        {speed}x
      </Button>

      <Button
        variant="ghost"
        size="icon-xs"
        onClick={() => seekTo(0)}
        title="Skip to start (Home)"
      >
        <SkipBack className="size-3.5" />
      </Button>

      <Button
        variant="ghost"
        size="icon-xs"
        onClick={() => stepFrame(-1)}
        title="Frame back (,)"
      >
        <ChevronLeft className="size-3.5" />
      </Button>

      <Button
        variant="ghost"
        size="icon-xs"
        onClick={togglePlay}
        title="Play/Pause (Space)"
      >
        {isPlaying ? (
          <Pause className="size-3.5" />
        ) : (
          <Play className="size-3.5" />
        )}
      </Button>

      <Button
        variant="ghost"
        size="icon-xs"
        onClick={() => stepFrame(1)}
        title="Frame forward (.)"
      >
        <ChevronRight className="size-3.5" />
      </Button>

      <Button
        variant="ghost"
        size="icon-xs"
        onClick={() => seekTo(duration)}
        title="Skip to end (End)"
      >
        <SkipForward className="size-3.5" />
      </Button>

      <span className="font-mono text-sm tabular-nums text-muted-foreground ml-2">
        {formatTime(currentTime)} / {formatTime(duration)}
      </span>
    </div>
  );
}
