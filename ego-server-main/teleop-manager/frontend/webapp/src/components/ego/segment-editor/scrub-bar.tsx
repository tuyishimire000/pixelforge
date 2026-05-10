// Custom scrub bar replacing native video controls.
// Track with buffer bar, highlight progress, range overlay, and hover preview.

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";

const FRAME_DURATION = 1 / 30;

interface ScrubBarProps {
  videoRef: RefObject<HTMLVideoElement | null>;
  getNearestFrame: (time: number) => { time: number; dataURL: string } | null;
}

function formatTime(sec: number): string {
  if (!sec || sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const ms = Math.floor((sec % 1) * 10);
  return `${m}:${String(s).padStart(2, "0")}.${ms}`;
}

export function ScrubBar({ videoRef, getNearestFrame }: ScrubBarProps) {
  const currentTime = useSegmentEditorStore((s) => s.currentTime);
  const duration = useSegmentEditorStore((s) => s.duration);
  const setCurrentTime = useSegmentEditorStore((s) => s.setCurrentTime);

  const [isScrubbing, setIsScrubbing] = useState(false);
  const [scrubHover, setScrubHover] = useState<{
    x: number;
    time: number;
  } | null>(null);
  const [bufferPct, setBufferPct] = useState(0);
  const wasPlayingRef = useRef(false);

  const progressPct = duration > 0 ? (currentTime / duration) * 100 : 0;

  const updateBuffer = useCallback(() => {
    const v = videoRef.current;
    if (!v || !v.duration) return;
    const buf = v.buffered;
    if (buf.length > 0) {
      setBufferPct((buf.end(buf.length - 1) / v.duration) * 100);
    }
  }, [videoRef]);

  // Attach progress listener
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    video.addEventListener("progress", updateBuffer);
    return () => video.removeEventListener("progress", updateBuffer);
  }, [videoRef, updateBuffer]);

  const finishScrub = useCallback(() => {
    setIsScrubbing(false);
    if (
      document.activeElement instanceof HTMLInputElement &&
      document.activeElement.type === "range"
    ) {
      document.activeElement.blur();
    }
    if (wasPlayingRef.current && videoRef.current) {
      videoRef.current.play();
    }
  }, [videoRef]);

  const onScrubStart = useCallback(
    (e: React.MouseEvent<HTMLInputElement>) => {
      wasPlayingRef.current = !!(
        videoRef.current && !videoRef.current.paused
      );
      if (videoRef.current && !videoRef.current.paused) {
        videoRef.current.pause();
      }
      setIsScrubbing(true);
      const value = parseFloat((e.target as HTMLInputElement).value);
      if (videoRef.current) {
        videoRef.current.currentTime = value;
        setCurrentTime(value);
      }
      document.removeEventListener("mouseup", finishScrub);
      document.addEventListener("mouseup", finishScrub, { once: true });
    },
    [videoRef, setCurrentTime, finishScrub],
  );

  const onScrubChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const value = parseFloat(e.target.value);
      if (videoRef.current) {
        videoRef.current.currentTime = value;
        setCurrentTime(value);
      }
    },
    [videoRef, setCurrentTime],
  );

  const onHover = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (isScrubbing) {
        setScrubHover(null);
        return;
      }
      const rect = e.currentTarget.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const pct = Math.max(0, Math.min(1, x / rect.width));
      const time = pct * duration;
      setScrubHover({ x, time });
    },
    [isScrubbing, duration],
  );

  return (
    <div
      className="relative h-6 group cursor-pointer"
      onMouseMove={onHover}
      onMouseLeave={() => setScrubHover(null)}
    >
      {/* Track background */}
      <div className="absolute top-2.5 left-0 right-0 h-1 bg-muted rounded-sm overflow-hidden">
        {/* Buffer bar */}
        <div
          className="absolute inset-y-0 left-0 bg-muted-foreground/20 rounded-sm"
          style={{ width: `${bufferPct}%` }}
        />
        {/* Progress bar */}
        <div
          className="absolute inset-y-0 left-0 bg-highlight rounded-sm"
          style={{ width: `${progressPct}%` }}
        />
      </div>

      {/* Range input overlay */}
      <input
        type="range"
        className="absolute inset-0 w-full opacity-0 cursor-pointer"
        min={0}
        max={duration || 0}
        step={FRAME_DURATION}
        value={currentTime}
        onMouseDown={onScrubStart}
        onChange={onScrubChange}
      />

      {/* Hover preview */}
      {scrubHover && !isScrubbing && (() => {
        const frame = getNearestFrame(scrubHover.time);
        if (!frame) return null;
        return (
          <div
            className="absolute bottom-8 -translate-x-1/2 pointer-events-none z-20"
            style={{ left: scrubHover.x }}
          >
            <img
              src={frame.dataURL}
              alt=""
              className="w-40 h-[90px] object-cover rounded border border-border shadow-lg"
            />
            <span className="block text-center text-[10px] font-mono text-muted-foreground mt-0.5">
              {formatTime(scrubHover.time)}
            </span>
          </div>
        );
      })()}
    </div>
  );
}
