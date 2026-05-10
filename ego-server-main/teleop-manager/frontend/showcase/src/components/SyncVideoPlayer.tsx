"use client";

/**
 * SyncVideoPlayer — synchronized multi-camera video player for the showcase app.
 *
 * Ported from frontend/webapp/src/components/video/sync-video-player.tsx.
 * Key features:
 * - All videos stay mounted (hidden with display:none) to maintain sync
 * - Primary video as time reference, drift correction every 500ms
 * - Camera toggles, grid/single view, keyboard shortcuts
 * - Play/pause, seek, frame step, speed control
 */

import { useState, useRef, useEffect, useCallback } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useIsMobile } from "@/hooks/use-mobile";

export interface VideoSource {
  name: string;
  url: string;
}

export interface SyncVideoPlayerProps {
  videos: VideoSource[];
  defaultSpeed?: number;
  defaultGrid?: boolean;
  gridCols?: 1 | 2 | 3 | 4;
  showCameraFilter?: boolean;
  /** Called on every timeupdate with current time in seconds */
  onTimeUpdate?: (time: number) => void;
  /** External seek request — player will seek to this time when it changes */
  externalSeekTime?: number;
}

const SPEED_OPTIONS = [0.25, 0.5, 1, 1.5, 2, 4] as const;
const SPEED_STORAGE_KEY = "syncVideoPlayerSpeed";
const SYNC_DRIFT_THRESHOLD = 0.05;
const SYNC_INTERVAL_FALLBACK_MS = 200;

function nextSpeed(current: number, direction: 1 | -1): number {
  const idx = SPEED_OPTIONS.indexOf(current as (typeof SPEED_OPTIONS)[number]);
  if (idx === -1) return 1;
  const len = SPEED_OPTIONS.length;
  return SPEED_OPTIONS[(idx + direction + len) % len]!;
}

function formatTime(seconds: number): string {
  if (!isFinite(seconds) || seconds < 0) return "0:00";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export default function SyncVideoPlayer({
  videos,
  defaultSpeed = 1,
  defaultGrid = true,
  gridCols = 2,
  showCameraFilter = true,
  onTimeUpdate: onTimeUpdateProp,
  externalSeekTime,
}: SyncVideoPlayerProps) {
  const [selectedCamera, setSelectedCamera] = useState<string | null>(null);
  const [gridView, setGridView] = useState(defaultGrid);
  const [visibleCameras, setVisibleCameras] = useState<Set<string>>(() => new Set());
  const [isPlaying, setIsPlaying] = useState(false);
  const [speed, setSpeed] = useState(() => {
    if (typeof window === "undefined") return defaultSpeed;
    try {
      const raw = window.localStorage.getItem(SPEED_STORAGE_KEY);
      if (!raw) return defaultSpeed;
      const parsed = Number(raw);
      if (SPEED_OPTIONS.includes(parsed as (typeof SPEED_OPTIONS)[number])) return parsed;
    } catch { /* ignore */ }
    return defaultSpeed;
  });
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [isScrubbing, setIsScrubbing] = useState(false);

  const isPlayingRef = useRef(false);
  const isScrubbingRef = useRef(false);
  const speedRef = useRef(defaultSpeed);
  const currentTimeRef = useRef(0);
  isPlayingRef.current = isPlaying;
  isScrubbingRef.current = isScrubbing;
  speedRef.current = speed;
  currentTimeRef.current = currentTime;

  const isMobile = useIsMobile();

  const videoRefs = useRef<Map<string, HTMLVideoElement>>(new Map());
  const primaryName = videos[0]?.name ?? null;
  const containerRef = useRef<HTMLDivElement>(null);
  const wasPlayingBeforeScrub = useRef(false);

  // On mobile, only one camera is active at a time
  const activeCamera = isMobile ? (selectedCamera ?? primaryName) : null;

  // Auto-select first camera
  useEffect(() => {
    if (videos.length > 0 && selectedCamera === null) {
      setSelectedCamera(videos[0]!.name);
    }
  }, [videos, selectedCamera]);

  // Initialize visible cameras
  useEffect(() => {
    const names = videos.map((v) => v.name);
    if (names.length === 0) { setVisibleCameras(new Set()); return; }
    const next = new Set(names);
    setVisibleCameras(next);
  }, [videos]);

  // Reset state when videos change
  const prevVideosKey = useRef("");
  useEffect(() => {
    const key = videos.map((v) => v.url).join("|");
    if (key !== prevVideosKey.current) {
      prevVideosKey.current = key;
      setIsPlaying(false);
      isPlayingRef.current = false;
      setCurrentTime(0);
      setDuration(0);
      setIsScrubbing(false);
    }
  }, [videos]);

  const getAllVideos = useCallback((): HTMLVideoElement[] => {
    if (activeCamera) {
      const vid = videoRefs.current.get(activeCamera);
      return vid ? [vid] : [];
    }
    return Array.from(videoRefs.current.values());
  }, [activeCamera]);

  const getPrimary = useCallback((): HTMLVideoElement | null => {
    const name = activeCamera ?? primaryName;
    return name ? (videoRefs.current.get(name) ?? null) : null;
  }, [activeCamera, primaryName]);

  const getSafeDuration = useCallback((): number => {
    let min = Infinity;
    for (const v of getAllVideos()) {
      if (v.duration && isFinite(v.duration)) min = Math.min(min, v.duration);
    }
    // Fall back to duration state (set by any prior loadedmetadata) so that
    // seeking still works during the brief gap after a mobile camera switch
    return isFinite(min) ? min : duration;
  }, [getAllVideos, duration]);

  const syncAllToTime = useCallback((time: number) => {
    for (const vid of getAllVideos()) {
      if (Math.abs(vid.currentTime - time) > SYNC_DRIFT_THRESHOLD) vid.currentTime = time;
    }
  }, [getAllVideos]);

  // Frame-accurate drift correction using requestVideoFrameCallback
  // On mobile only one video is loaded, so sync is unnecessary
  useEffect(() => {
    if (!isPlaying || isMobile) return;
    const primary = getPrimary();
    if (!primary) return;

    const correctDrift = () => {
      if (isScrubbingRef.current) return;
      const refTime = primary.currentTime;
      for (const vid of getAllVideos()) {
        if (vid === primary) continue;
        if (Math.abs(vid.currentTime - refTime) > SYNC_DRIFT_THRESHOLD) vid.currentTime = refTime;
      }
    };

    // Feature detection — fall back to tighter polling if rVFC unavailable
    if (!('requestVideoFrameCallback' in HTMLVideoElement.prototype)) {
      const interval = setInterval(correctDrift, SYNC_INTERVAL_FALLBACK_MS);
      return () => clearInterval(interval);
    }

    // rVFC is one-shot (like rAF) — re-register each frame
    let cancelled = false;
    let handle: number;
    const onFrame = () => {
      if (cancelled) return;
      correctDrift();
      if (isPlayingRef.current) {
        handle = primary.requestVideoFrameCallback(onFrame);
      }
    };
    handle = primary.requestVideoFrameCallback(onFrame);

    return () => {
      cancelled = true;
      primary.cancelVideoFrameCallback(handle);
    };
  }, [isPlaying, isMobile, getPrimary, getAllVideos]);

  const play = useCallback(() => {
    const primary = getPrimary();
    if (!primary) return;
    const s = speedRef.current;
    for (const vid of getAllVideos()) {
      vid.playbackRate = s;
      vid.play().catch(() => {});
    }
    setIsPlaying(true);
    // rVFC drift correction handles sync on the next frame —
    // no need for a blocking syncAllToTime before play
  }, [getPrimary, getAllVideos]);

  const pause = useCallback(() => {
    for (const vid of getAllVideos()) vid.pause();
    setIsPlaying(false);
    const primary = getPrimary();
    if (primary) { syncAllToTime(primary.currentTime); setCurrentTime(primary.currentTime); }
  }, [getAllVideos, getPrimary, syncAllToTime]);

  const togglePlay = useCallback(() => { isPlayingRef.current ? pause() : play(); }, [play, pause]);

  const seekTo = useCallback((time: number) => {
    const clamped = Math.max(0, Math.min(time, getSafeDuration()));
    syncAllToTime(clamped);
    setCurrentTime(clamped);
  }, [getSafeDuration, syncAllToTime]);

  const stepFrame = useCallback((direction: 1 | -1) => {
    pause();
    const primary = getPrimary();
    if (!primary) return;
    seekTo(primary.currentTime + direction * (1 / 30));
  }, [pause, getPrimary, seekTo]);

  const skip = useCallback((seconds: number) => {
    const primary = getPrimary();
    if (!primary) return;
    seekTo(primary.currentTime + seconds);
  }, [getPrimary, seekTo]);

  const changeSpeed = useCallback((newSpeed: number) => {
    setSpeed(newSpeed);
    speedRef.current = newSpeed;
    try { window.localStorage.setItem(SPEED_STORAGE_KEY, String(newSpeed)); } catch { /* ignore */ }
    for (const vid of getAllVideos()) vid.playbackRate = newSpeed;
  }, [getAllVideos]);

  const goToStart = useCallback(() => seekTo(0), [seekTo]);
  const goToEnd = useCallback(() => seekTo(duration), [seekTo, duration]);

  // Video event handlers
  const onTimeUpdate = useCallback((e: React.SyntheticEvent<HTMLVideoElement>) => {
    if (isScrubbingRef.current) return;
    const t = e.currentTarget.currentTime;
    setCurrentTime(t);
    onTimeUpdateProp?.(t);
  }, [onTimeUpdateProp]);

  const onLoadedMetadata = useCallback((e: React.SyntheticEvent<HTMLVideoElement>) => {
    const vid = e.currentTarget;
    if (vid.duration && isFinite(vid.duration)) {
      setDuration((prev) => prev === 0 ? vid.duration : Math.min(prev, vid.duration));
    }
  }, []);

  const onEnded = useCallback(() => setIsPlaying(false), []);

  // Scrub handlers
  const onScrubStart = useCallback(() => {
    wasPlayingBeforeScrub.current = isPlayingRef.current;
    setIsScrubbing(true);
    for (const vid of getAllVideos()) vid.pause();
  }, [getAllVideos]);

  const onScrubChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const time = parseFloat(e.target.value);
    setCurrentTime(time);
    syncAllToTime(time);
  }, [syncAllToTime]);

  const onScrubEnd = useCallback(() => {
    setIsScrubbing(false);
    if (wasPlayingBeforeScrub.current) {
      const s = speedRef.current;
      for (const vid of getAllVideos()) { vid.playbackRate = s; vid.play().catch(() => {}); }
      setIsPlaying(true);
    }
  }, [getAllVideos]);

  // External seek (from ParquetViewer chart click)
  const lastExternalSeek = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (externalSeekTime !== undefined && externalSeekTime !== lastExternalSeek.current) {
      lastExternalSeek.current = externalSeekTime;
      seekTo(externalSeekTime);
    }
  }, [externalSeekTime, seekTo]);

  // On mobile, seek the newly active video to the current playback time.
  // Reads currentTimeRef instead of currentTime state to avoid re-running
  // (and cleaning up the loadedmetadata listener) on every timeupdate.
  const prevActiveCamera = useRef<string | null>(null);
  useEffect(() => {
    if (!isMobile || !activeCamera) return;
    if (prevActiveCamera.current === activeCamera) return;
    prevActiveCamera.current = activeCamera;

    const vid = videoRefs.current.get(activeCamera);
    if (!vid) return;

    const savedTime = currentTimeRef.current;
    const wasPlaying = isPlayingRef.current;

    const onReady = () => {
      vid.currentTime = savedTime;
      vid.playbackRate = speedRef.current;
      if (wasPlaying) vid.play().catch(() => {});
    };

    if (vid.readyState >= 1) {
      onReady();
    } else {
      vid.addEventListener("loadedmetadata", onReady, { once: true });
      return () => vid.removeEventListener("loadedmetadata", onReady);
    }
  }, [isMobile, activeCamera]);

  // Keyboard shortcuts
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    function handleKey(e: KeyboardEvent) {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      switch (e.code) {
        case "Space": e.preventDefault(); togglePlay(); break;
        case "ArrowLeft": if (!e.shiftKey) { e.preventDefault(); skip(-5); } break;
        case "ArrowRight": if (!e.shiftKey) { e.preventDefault(); skip(5); } break;
        case "Comma": e.preventDefault(); stepFrame(-1); break;
        case "Period": e.preventDefault(); stepFrame(1); break;
        case "BracketLeft": e.preventDefault(); changeSpeed(nextSpeed(speedRef.current, -1)); break;
        case "BracketRight": e.preventDefault(); changeSpeed(nextSpeed(speedRef.current, 1)); break;
        case "Home": e.preventDefault(); goToStart(); break;
        case "End": e.preventDefault(); goToEnd(); break;
      }
    }
    el.addEventListener("keydown", handleKey);
    return () => el.removeEventListener("keydown", handleKey);
  }, [togglePlay, skip, stepFrame, changeSpeed, goToStart, goToEnd]);

  const setVideoRef = useCallback((name: string) => (el: HTMLVideoElement | null) => {
    if (el) { videoRefs.current.set(name, el); el.playbackRate = speedRef.current; }
    else videoRefs.current.delete(name);
  }, []);

  const isVisible = useCallback((name: string) => {
    if (isMobile) return name === (selectedCamera ?? primaryName);
    if (gridView) return visibleCameras.has(name);
    return name === (selectedCamera ?? primaryName);
  }, [isMobile, gridView, visibleCameras, selectedCamera, primaryName]);

  if (videos.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-64 text-muted-foreground gap-2">
        <span className="text-sm">No videos available</span>
      </div>
    );
  }

  const showGrid = gridView && !isMobile;
  const visibleCount = showGrid ? videos.filter((v) => visibleCameras.has(v.name)).length : 1;
  const effectiveCols = showGrid ? Math.min(gridCols, Math.max(visibleCount, 1)) : 1;
  const gridColsClass = effectiveCols === 1 ? "grid-cols-1" : effectiveCols === 3 ? "grid-cols-1 sm:grid-cols-3" : effectiveCols === 4 ? "grid-cols-1 sm:grid-cols-2 lg:grid-cols-4" : "grid-cols-1 sm:grid-cols-2";
  const gridRows = showGrid && videos.length > 1 ? Math.ceil(Math.max(visibleCount, 1) / effectiveCols) : 1;
  const progress = duration > 0 ? (currentTime / duration) * 100 : 0;

  return (
    <div ref={containerRef} tabIndex={0} className="flex flex-col gap-2 w-full outline-none focus:ring-0">
      {/* Camera selector + grid toggle */}
      <div className="flex items-center gap-1.5 flex-wrap flex-shrink-0">
        {videos.length > 1 && showCameraFilter && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[10px] uppercase tracking-wider text-muted-foreground ml-2">Show</span>
            {videos.map((vid) => {
              const active = isMobile
                ? vid.name === (selectedCamera ?? primaryName)
                : gridView
                  ? visibleCameras.has(vid.name)
                  : vid.name === (selectedCamera ?? primaryName);
              return (
                <Button
                  key={`vis-${vid.name}`}
                  variant={active ? "default" : "outline"}
                  size="sm"
                  className="h-6 text-[10px] px-2"
                  onClick={() => {
                    if (isMobile) {
                      setSelectedCamera(vid.name);
                    } else if (gridView) {
                      setVisibleCameras((prev) => {
                        const next = new Set(prev);
                        if (next.has(vid.name)) { if (next.size === 1) return next; next.delete(vid.name); }
                        else next.add(vid.name);
                        return next;
                      });
                    } else {
                      setSelectedCamera(vid.name);
                    }
                  }}
                >
                  {vid.name}
                </Button>
              );
            })}
          </div>
        )}
        {videos.length > 1 && !isMobile && (
          <Button
            variant={gridView ? "default" : "outline"}
            size="sm"
            className="h-7 text-xs px-2 ml-auto"
            onClick={() => setGridView(!gridView)}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="7" height="7" /><rect x="14" y="3" width="7" height="7" /><rect x="3" y="14" width="7" height="7" /><rect x="14" y="14" width="7" height="7" />
            </svg>
          </Button>
        )}
      </div>

      {/* Video display */}
      <div className="relative flex-1 min-h-0 overflow-hidden">
        <div
          className={cn("h-full min-h-0", showGrid && videos.length > 1 ? `grid ${gridColsClass} gap-2` : "")}
          style={showGrid && videos.length > 1 ? { gridTemplateRows: `repeat(${gridRows}, minmax(0, 1fr))` } : undefined}
        >
          {videos.map((vid) => {
            const visible = isVisible(vid.name);
            return (
              <div key={vid.name} className={cn("flex flex-col gap-1 min-h-0", !visible && "hidden")}>
                {showGrid && videos.length > 1 && (
                  <span className="text-[10px] font-medium text-muted-foreground uppercase tracking-wider">{vid.name}</span>
                )}
                <video
                  ref={setVideoRef(vid.name)}
                  src={isMobile && vid.name !== (selectedCamera ?? primaryName) ? "" : vid.url}
                  preload="metadata"
                  playsInline
                  muted
                  crossOrigin="anonymous"
                  onTimeUpdate={vid.name === (activeCamera ?? primaryName) ? onTimeUpdate : undefined}
                  onLoadedMetadata={onLoadedMetadata}
                  onEnded={vid.name === (activeCamera ?? primaryName) ? onEnded : undefined}
                  onClick={togglePlay}
                  className="w-full flex-1 min-h-0 rounded-lg object-contain bg-black/20 cursor-pointer"
                />
              </div>
            );
          })}
        </div>
      </div>

      {/* Transport controls */}
      <div className="flex flex-col gap-1.5">
        {/* Scrub bar */}
        <div className="group relative flex items-center gap-2">
          <span className="text-[10px] tabular-nums text-muted-foreground w-9 text-right shrink-0">{formatTime(currentTime)}</span>
          <div className="relative flex-1 h-5 flex items-center">
            <div className="absolute inset-x-0 h-1 rounded-full bg-white/[0.08]" />
            <div className="absolute left-0 h-1 rounded-full bg-highlight transition-[width] duration-75" style={{ width: `${progress}%` }} />
            <input
              type="range"
              min={0}
              max={duration || 1}
              step={0.01}
              value={currentTime}
              onMouseDown={onScrubStart}
              onTouchStart={onScrubStart}
              onChange={onScrubChange}
              onMouseUp={onScrubEnd}
              onTouchEnd={onScrubEnd}
              className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10"
            />
            <div
              className="absolute top-1/2 -translate-y-1/2 size-3 rounded-full bg-highlight shadow-sm pointer-events-none transition-opacity opacity-0 group-hover:opacity-100"
              style={{ left: `calc(${progress}% - 6px)` }}
            />
          </div>
          <span className="text-[10px] tabular-nums text-muted-foreground w-9 shrink-0">{formatTime(duration)}</span>
        </div>

        {/* Button row — three-column layout keeps transport centered */}
        <div className="flex items-center gap-1">
          {/* Left: speed */}
          <div className="flex-1 flex justify-start">
            <Button
              variant="ghost"
              size="sm"
              className={cn("h-7 text-xs px-2 tabular-nums", speed !== 1 && "text-highlight font-semibold")}
              onClick={() => changeSpeed(nextSpeed(speed, 1))}
            >
              {speed}x
            </Button>
          </div>

          {/* Center: transport */}
          <div className="flex items-center gap-1">
            <Button variant="ghost" size="icon" className="size-7" onClick={goToStart}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m17 18-6-6 6-6" /><path d="M7 6v12" /></svg>
            </Button>
            <Button variant="ghost" size="icon" className="size-7" onClick={() => stepFrame(-1)}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="19 20 9 12 19 4 19 20" /><line x1="5" y1="19" x2="5" y2="5" /></svg>
            </Button>
            <Button variant="outline" size="icon" className="size-8" onClick={togglePlay}>
              {isPlaying ? (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="6" y="4" width="4" height="16" /><rect x="14" y="4" width="4" height="16" /></svg>
              ) : (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="6 3 20 12 6 21 6 3" /></svg>
              )}
            </Button>
            <Button variant="ghost" size="icon" className="size-7" onClick={() => stepFrame(1)}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="5 4 15 12 5 20 5 4" /><line x1="19" y1="5" x2="19" y2="19" /></svg>
            </Button>
            <Button variant="ghost" size="icon" className="size-7" onClick={goToEnd}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m7 18 6-6-6-6" /><path d="M17 6v12" /></svg>
            </Button>
          </div>

          {/* Right: spacer to balance */}
          <div className="flex-1" />
        </div>
      </div>
    </div>
  );
}
