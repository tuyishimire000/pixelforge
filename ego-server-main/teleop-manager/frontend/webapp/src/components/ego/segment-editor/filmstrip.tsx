// Filmstrip thumbnail strip with sliding window.
// Uses a hidden <video> + <canvas> for progressive frame capture.
// Renders segment overlays, pending mark, and playhead on top.

import {
  useEffect,
  useRef,
  useState,
  useCallback,
  useImperativeHandle,
  forwardRef,
  type RefObject,
} from "react";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";

const FILMSTRIP_INTERVAL = 2; // seconds between captures
const FILMSTRIP_MAX = 60;
const FILMSTRIP_VISIBLE = 10;
const FILMSTRIP_W = 160;
const FILMSTRIP_H = 90;

function formatTime(sec: number): string {
  if (!sec || sec < 0) sec = 0;
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

interface FilmstripFrame {
  time: number;
  dataURL: string;
}

export interface FilmstripHandle {
  getNearestFrame: (time: number) => FilmstripFrame | null;
}

interface FilmstripProps {
  videoUrl: string;
  videoRef: RefObject<HTMLVideoElement | null>;
}

export const Filmstrip = forwardRef<FilmstripHandle, FilmstripProps>(
  function Filmstrip({ videoUrl, videoRef }, ref) {
    const segments = useSegmentEditorStore((s) => s.segments);
    const currentTime = useSegmentEditorStore((s) => s.currentTime);
    const duration = useSegmentEditorStore((s) => s.duration);
    const markStart = useSegmentEditorStore((s) => s.markStart);
    const selectedIndex = useSegmentEditorStore((s) => s.selectedIndex);
    const setSelectedIndex = useSegmentEditorStore((s) => s.setSelectedIndex);
    const setCurrentTime = useSegmentEditorStore((s) => s.setCurrentTime);

    const [filmstrip, setFilmstrip] = useState<FilmstripFrame[]>([]);
    const [filmstripTotal, setFilmstripTotal] = useState(0);
    const [loading, setLoading] = useState(false);
    const thumbVideoRef = useRef<HTMLVideoElement>(null);
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const stripOffsetRef = useRef(0);

    // Expose getNearestFrame
    const getNearestFrame = useCallback(
      (time: number): FilmstripFrame | null => {
        if (filmstrip.length === 0) return null;
        let best = filmstrip[0]!;
        let bestDist = Math.abs(time - best.time);
        for (let i = 1; i < filmstrip.length; i++) {
          const dist = Math.abs(time - filmstrip[i]!.time);
          if (dist < bestDist) {
            best = filmstrip[i]!;
            bestDist = dist;
          }
        }
        return best;
      },
      [filmstrip],
    );

    useImperativeHandle(ref, () => ({ getNearestFrame }), [getNearestFrame]);

    // Capture filmstrip frames progressively
    useEffect(() => {
      const tv = thumbVideoRef.current;
      const canvas = canvasRef.current;
      if (!tv || !canvas || !videoUrl || !duration) return;

      const n = Math.min(
        FILMSTRIP_MAX,
        Math.max(1, Math.floor(duration / FILMSTRIP_INTERVAL)),
      );
      setFilmstripTotal(n);
      const step = duration / n;
      const times: number[] = [];
      for (let i = 0; i < n; i++) {
        times.push(step * i + step / 2);
      }

      let cancelled = false;
      const results: FilmstripFrame[] = [];
      const ctx = canvas.getContext("2d")!;
      canvas.width = FILMSTRIP_W;
      canvas.height = FILMSTRIP_H;
      setLoading(true);

      if (tv.src !== videoUrl) {
        tv.src = videoUrl;
      }

      const captureNext = (idx: number) => {
        if (cancelled || idx >= times.length) {
          if (!cancelled) setLoading(false);
          return;
        }
        tv.currentTime = times[idx]!;
        const onSeeked = () => {
          tv.removeEventListener("seeked", onSeeked);
          if (cancelled) return;
          ctx.drawImage(tv, 0, 0, FILMSTRIP_W, FILMSTRIP_H);
          results.push({
            time: times[idx]!,
            dataURL: canvas.toDataURL("image/jpeg", 0.6),
          });
          setFilmstrip([...results]);
          captureNext(idx + 1);
        };
        tv.addEventListener("seeked", onSeeked);
      };

      const start = () => captureNext(0);
      if (tv.readyState >= 2) {
        start();
      } else {
        tv.onloadeddata = start;
      }

      return () => {
        cancelled = true;
      };
    }, [videoUrl, duration]);

    // Reset on videoUrl change
    useEffect(() => {
      setFilmstrip([]);
      setFilmstripTotal(0);
      stripOffsetRef.current = 0;
    }, [videoUrl]);

    // Sliding window logic
    let visibleFrames = filmstrip;
    let windowStart = 0;
    let windowEnd = duration;

    if (filmstripTotal > FILMSTRIP_VISIBLE && filmstrip.length > 0) {
      let closestIdx = 0;
      let minDist = Infinity;
      for (let i = 0; i < filmstrip.length; i++) {
        const dist = Math.abs(filmstrip[i]!.time - currentTime);
        if (dist < minDist) {
          minDist = dist;
          closestIdx = i;
        }
      }

      const maxOffset = Math.max(0, filmstrip.length - FILMSTRIP_VISIBLE);
      let offset = stripOffsetRef.current;
      if (
        closestIdx <= offset ||
        closestIdx >= offset + FILMSTRIP_VISIBLE - 1
      ) {
        const half = Math.floor(FILMSTRIP_VISIBLE / 2);
        offset = Math.max(0, closestIdx - half);
      }
      offset = Math.min(offset, maxOffset);
      stripOffsetRef.current = offset;

      const endIdx = Math.min(offset + FILMSTRIP_VISIBLE, filmstrip.length);
      visibleFrames = filmstrip.slice(offset, endIdx);
      const step = duration / filmstripTotal;
      windowStart = Math.max(0, filmstrip[offset]!.time - step / 2);
      windowEnd = Math.min(
        duration,
        filmstrip[endIdx - 1]!.time + step / 2,
      );
    }

    const windowPct = (time: number) => {
      const range = windowEnd - windowStart;
      if (range <= 0) return 0;
      return Math.max(
        0,
        Math.min(100, ((time - windowStart) / range) * 100),
      );
    };

    const seekTo = (sec: number) => {
      if (videoRef.current) {
        videoRef.current.currentTime = sec;
      }
      setCurrentTime(sec);
    };

    if (duration <= 0) return null;

    return (
      <>
        {/* Hidden capture elements */}
        <video
          ref={thumbVideoRef}
          preload="auto"
          muted
          crossOrigin="anonymous"
          className="hidden"
        />
        <canvas ref={canvasRef} className="hidden" />

        <div className="relative rounded-md overflow-hidden bg-black/30">
          {/* Filmstrip frames */}
          <div className="flex">
            {loading && filmstrip.length === 0 && (
              <div className="flex items-center justify-center w-full h-[60px] text-xs text-muted-foreground">
                Loading filmstrip...
              </div>
            )}
            {visibleFrames.map((frame) => (
              <div
                key={frame.time}
                className="flex-1 min-w-0 cursor-pointer relative"
                onClick={() => seekTo(frame.time)}
                title={formatTime(frame.time)}
              >
                <img
                  src={frame.dataURL}
                  alt=""
                  className="w-full h-[60px] object-cover"
                />
              </div>
            ))}
          </div>

          {/* Segment overlays */}
          {visibleFrames.length > 0 &&
            segments.map((seg, i) => {
              const left = windowPct(seg.start_sec);
              const right = windowPct(seg.end_sec);
              const width = right - left;
              if (width <= 0) return null;
              return (
                <div
                  key={seg.id}
                  className={`absolute top-0 bottom-0 border rounded-sm cursor-pointer
                    ${selectedIndex === i ? "bg-success/40 border-success/80" : "bg-success/25 border-success/60"}
                  `}
                  style={{ left: `${left}%`, width: `${width}%` }}
                  onClick={(e) => {
                    e.stopPropagation();
                    setSelectedIndex(i);
                    seekTo(seg.start_sec);
                  }}
                />
              );
            })}

          {/* Pending mark */}
          {visibleFrames.length > 0 && markStart !== null && (() => {
            const left = windowPct(markStart);
            const right = windowPct(currentTime);
            const width = right - left;
            return width > 0 ? (
              <div
                className="absolute top-0 bottom-0 border border-dashed border-warning bg-warning/10"
                style={{ left: `${left}%`, width: `${width}%` }}
              />
            ) : null;
          })()}

          {/* Playhead line */}
          {visibleFrames.length > 0 && (
            <div
              className="absolute top-0 bottom-0 w-px bg-foreground z-10"
              style={{ left: `${windowPct(currentTime)}%` }}
            />
          )}

          {/* Window position indicator */}
          {filmstripTotal > FILMSTRIP_VISIBLE && (
            <div className="absolute bottom-0 right-0 text-[9px] font-mono text-muted-foreground bg-black/60 px-1.5 py-0.5 rounded-tl">
              {formatTime(windowStart)} — {formatTime(windowEnd)}
            </div>
          )}
        </div>
      </>
    );
  },
);
