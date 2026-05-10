/**
 * SyncVideoPlayer — synchronized multi-video player with transport controls.
 *
 * Plays an arbitrary number of videos in perfect sync. Supports:
 * - Camera selector tabs + grid view (like the old MultiCameraPlayer)
 * - Unified play/pause, scrub, fast-forward/rewind
 * - Playback speed control (0.25x–4x)
 * - Frame-by-frame stepping
 * - Keyboard shortcuts (space, arrows, bracket keys)
 * - Responsive: single or grid layout
 *
 * Architecture:
 * - ALL video elements stay mounted (hidden ones use display:none) to maintain
 *   sync and avoid re-fetching. Only the primary video fires timeupdate.
 * - A periodic sync interval corrects drift every 500ms during playback.
 * - Refs use a stable Map keyed by video name, not affected by view changes.
 *
 * Usage:
 *   <SyncVideoPlayer
 *     videos={[{ name: "wrist", url: "..." }, { name: "env1", url: "..." }]}
 *   />
 */

import {
  useState,
  useRef,
  useEffect,
  useCallback,
  useMemo,
  forwardRef,
  useImperativeHandle,
  type ReactNode,
} from "react";
import { Button } from "@/components/ui/button";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import {
  Play,
  Pause,
  SkipBack,
  SkipForward,
  ChevronFirst,
  ChevronLast,
  LayoutGrid,
  Gauge,
  Film,
} from "lucide-react";

// ─── Types ───────────────────────────────────────────────────────────────────

export interface VideoSource {
  /** Display name (e.g. "wrist", "env1") */
  name: string;
  /** Presigned URL or blob URL */
  url: string;
}

export interface SyncVideoPlayerProps {
  /** Videos to display */
  videos: VideoSource[];
  /** Start in grid view? Default: false (single selected camera) */
  defaultGrid?: boolean;
  /** Default playback speed. Default: 1 */
  defaultSpeed?: number;
  /** Auto-play on load? Default: false */
  autoPlay?: boolean;
  /** Max columns in grid view. Default: 2 */
  gridCols?: 1 | 2 | 3 | 4;
  /** Optional content to render in the controls bar (right side) */
  extraControls?: ReactNode;
  /** Enable multi-select toggles for grid view */
  showCameraFilter?: boolean;
  /** Initial set of cameras visible in grid view (defaults to all) */
  defaultVisibleCameras?: string[];
  /** Compact mode — smaller controls. Default: false */
  compact?: boolean;
  /** Class name for the root container */
  className?: string;
  /** Callback fired on every timeupdate from the primary video. Enables external sync (e.g. timeline playhead). */
  onTimeUpdate?: (time: number) => void;
  /** Optional overlay element rendered on top of the primary video (e.g. segment label badge). */
  overlay?: ReactNode;
}

/** Imperative API for controlling the video player from outside (e.g. timeline seek, keyboard shortcuts). */
export interface VideoPlayerHandle {
  play: () => void;
  pause: () => void;
  seekToFrame: (frame: number, fps?: number) => void;
  seekToTime: (seconds: number) => void;
  stepFrame: (direction: 1 | -1) => void;
  getCurrentTime: () => number;
  getDuration: () => number;
  isPlaying: () => boolean;
}

// ─── Speed presets ───────────────────────────────────────────────────────────

const SPEED_OPTIONS = [0.25, 0.5, 1, 1.5, 2, 4, 5, 10] as const;
const SPEED_STORAGE_KEY = "syncVideoPlayerSpeed";

function nextSpeed(current: number, direction: 1 | -1): number {
  const idx = SPEED_OPTIONS.indexOf(current as (typeof SPEED_OPTIONS)[number]);
  if (idx === -1) return 1;
  const len = SPEED_OPTIONS.length;
  const next = (idx + direction + len) % len;
  return SPEED_OPTIONS[next]!;
}

// ─── Time formatting ─────────────────────────────────────────────────────────

function formatTime(seconds: number): string {
  if (!isFinite(seconds) || seconds < 0) return "0:00";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

// ─── Sync drift threshold ────────────────────────────────────────────────────

/** Max acceptable drift between videos before re-syncing (seconds) */
const SYNC_DRIFT_THRESHOLD = 0.15;
/** How often to check/correct drift during playback (ms) */
const SYNC_INTERVAL_MS = 500;

// ─── Component ───────────────────────────────────────────────────────────────

export const SyncVideoPlayer = forwardRef<VideoPlayerHandle, SyncVideoPlayerProps>(function SyncVideoPlayer({
  videos,
  defaultGrid = false,
  defaultSpeed = 1,
  autoPlay = false,
  gridCols = 2,
  extraControls,
  showCameraFilter = true,
  defaultVisibleCameras,
  compact = false,
  className,
  onTimeUpdate: onTimeUpdateProp,
  overlay,
}, ref) {
  // ── State ──────────────────────────────────────────────────────────────────
  const [selectedCamera, setSelectedCamera] = useState<string | null>(null);
  const [gridView, setGridView] = useState(defaultGrid);
  const [visibleCameras, setVisibleCameras] = useState<Set<string>>(
    () => new Set(),
  );
  const [isPlaying, setIsPlaying] = useState(false);
  const [speed, setSpeed] = useState(() => {
    if (typeof window === "undefined") return defaultSpeed;
    try {
      const raw = window.localStorage.getItem(SPEED_STORAGE_KEY);
      if (!raw) return defaultSpeed;
      const parsed = Number(raw);
      if (SPEED_OPTIONS.includes(parsed as (typeof SPEED_OPTIONS)[number])) {
        return parsed;
      }
    } catch {
      // ignore storage errors
    }
    return defaultSpeed;
  });
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [isScrubbing, setIsScrubbing] = useState(false);

  // Use refs for values that callbacks need without stale closures
  const isPlayingRef = useRef(false);
  const isScrubbingRef = useRef(false);
  const speedRef = useRef(defaultSpeed);

  // Keep refs in sync with state
  isPlayingRef.current = isPlaying;
  isScrubbingRef.current = isScrubbing;
  speedRef.current = speed;

  // Refs for all video elements — keyed by video name.
  // ALL videos stay mounted (hidden with CSS) so refs are always valid.
  const videoRefs = useRef<Map<string, HTMLVideoElement>>(new Map());

  // The "primary" video we use for time tracking (first in list)
  const primaryName = videos[0]?.name ?? null;

  // Track how many videos have loaded metadata
  const loadedCountRef = useRef(0);
  const videoCountRef = useRef(videos.length);
  videoCountRef.current = videos.length;

  // ── Auto-select first camera ───────────────────────────────────────────────
  useEffect(() => {
    if (videos.length > 0 && selectedCamera === null) {
      setSelectedCamera(videos[0]!.name);
    }
  }, [videos, selectedCamera]);

  // Initialize visible cameras when the list changes
  useEffect(() => {
    const names = videos.map((v) => v.name);
    if (names.length === 0) {
      setVisibleCameras(new Set());
      return;
    }
    const defaults =
      defaultVisibleCameras && defaultVisibleCameras.length > 0
        ? defaultVisibleCameras
        : names;
    const next = new Set(defaults.filter((n) => names.includes(n)));
    if (next.size === 0) next.add(names[0]!);
    setVisibleCameras(next);
  }, [videos, defaultVisibleCameras]);

  // Keep selected camera aligned with visible set when not in grid view
  useEffect(() => {
    if (gridView) return;
    const names = videos.map((v) => v.name);
    if (names.length === 0) return;
    if (selectedCamera && visibleCameras.has(selectedCamera)) return;
    const next = names.find((n) => visibleCameras.has(n)) ?? names[0]!;
    setSelectedCamera(next);
  }, [gridView, visibleCameras, selectedCamera, videos]);

  // If multiple cameras are visible, prefer grid view.
  useEffect(() => {
    if (gridView) return;
    if (visibleCameras.size > 1) setGridView(true);
  }, [gridView, visibleCameras]);

  // ── Reset state when videos change (e.g. navigating between episodes) ─────
  const prevVideosKey = useRef("");
  useEffect(() => {
    const key = videos.map((v) => v.url).join("|");
    if (key !== prevVideosKey.current) {
      prevVideosKey.current = key;
      setIsPlaying(false);
      isPlayingRef.current = false;
      setCurrentTime(0);
      setDuration(0);
      loadedCountRef.current = 0;
      setIsScrubbing(false);
      isScrubbingRef.current = false;
      // Don't reset selectedCamera — keep user's choice if camera names match

      // Video elements are keyed by name+url so React unmounts the old
      // elements (aborting their decode pipeline) and mounts fresh ones.
      // No manual vid.pause()/vid.load() needed here.
    }
  }, [videos]);

  // ── Helpers ────────────────────────────────────────────────────────────────

  const getAllVideos = useCallback((): HTMLVideoElement[] => {
    return Array.from(videoRefs.current.values());
  }, []);

  const getPrimary = useCallback((): HTMLVideoElement | null => {
    return primaryName ? (videoRefs.current.get(primaryName) ?? null) : null;
  }, [primaryName]);

  /** Get the shortest duration across all loaded videos (safe seek boundary) */
  const getSafeDuration = useCallback((): number => {
    const vids = getAllVideos();
    if (vids.length === 0) return 0;
    let min = Infinity;
    for (const v of vids) {
      if (v.duration && isFinite(v.duration)) {
        min = Math.min(min, v.duration);
      }
    }
    return isFinite(min) ? min : 0;
  }, [getAllVideos]);

  // ── Sync all videos to a target time ───────────────────────────────────────

  const syncAllToTime = useCallback(
    (time: number) => {
      for (const vid of getAllVideos()) {
        if (Math.abs(vid.currentTime - time) > SYNC_DRIFT_THRESHOLD) {
          vid.currentTime = time;
        }
      }
    },
    [getAllVideos],
  );

  // ── Periodic drift correction during playback ──────────────────────────────

  useEffect(() => {
    if (!isPlaying) return;

    const interval = setInterval(() => {
      const primary = getPrimary();
      if (!primary || isScrubbingRef.current) return;

      const refTime = primary.currentTime;
      for (const vid of getAllVideos()) {
        if (vid === primary) continue;
        if (Math.abs(vid.currentTime - refTime) > SYNC_DRIFT_THRESHOLD) {
          vid.currentTime = refTime;
        }
      }
    }, SYNC_INTERVAL_MS);

    return () => clearInterval(interval);
  }, [isPlaying, getPrimary, getAllVideos]);

  // ── Playback controls ─────────────────────────────────────────────────────

  const play = useCallback(() => {
    const primary = getPrimary();
    if (!primary) return;
    // Ensure all are at primary's time before starting
    syncAllToTime(primary.currentTime);
    const currentSpeed = speedRef.current;
    for (const vid of getAllVideos()) {
      vid.playbackRate = currentSpeed;
      vid.play().catch(() => {
        // Browser may block autoplay — that's ok, user will click again
      });
    }
    setIsPlaying(true);
  }, [getPrimary, getAllVideos, syncAllToTime]);

  const pause = useCallback(() => {
    for (const vid of getAllVideos()) {
      vid.pause();
    }
    setIsPlaying(false);
    // Snap all to primary's time on pause for perfect sync
    const primary = getPrimary();
    if (primary) {
      const time = primary.currentTime;
      syncAllToTime(time);
      setCurrentTime(time);
    }
  }, [getAllVideos, getPrimary, syncAllToTime]);

  const togglePlay = useCallback(() => {
    if (isPlayingRef.current) pause();
    else play();
  }, [play, pause]);

  const seekTo = useCallback(
    (time: number) => {
      const safeDur = getSafeDuration();
      const clamped = Math.max(0, Math.min(time, safeDur));
      syncAllToTime(clamped);
      setCurrentTime(clamped);
    },
    [getSafeDuration, syncAllToTime],
  );

  const stepFrame = useCallback(
    (direction: 1 | -1) => {
      pause();
      const primary = getPrimary();
      if (!primary) return;
      // Assume ~30fps
      const step = direction * (1 / 30);
      seekTo(primary.currentTime + step);
    },
    [pause, getPrimary, seekTo],
  );

  const skip = useCallback(
    (seconds: number) => {
      const primary = getPrimary();
      if (!primary) return;
      seekTo(primary.currentTime + seconds);
    },
    [getPrimary, seekTo],
  );

  const changeSpeed = useCallback(
    (newSpeed: number) => {
      setSpeed(newSpeed);
      speedRef.current = newSpeed;
      if (typeof window !== "undefined") {
        try {
          window.localStorage.setItem(SPEED_STORAGE_KEY, String(newSpeed));
        } catch {
          // ignore storage errors
        }
      }
      for (const vid of getAllVideos()) {
        vid.playbackRate = newSpeed;
      }
    },
    [getAllVideos],
  );

  const goToStart = useCallback(() => seekTo(0), [seekTo]);
  const goToEnd = useCallback(() => seekTo(duration), [seekTo, duration]);

  // ── Imperative ref API (for external control via VideoPlayerHandle) ────────

  useImperativeHandle(ref, () => ({
    play,
    pause,
    seekToFrame: (frame: number, fps = 30) => seekTo(frame / fps),
    seekToTime: (seconds: number) => seekTo(seconds),
    stepFrame,
    getCurrentTime: () => getPrimary()?.currentTime ?? 0,
    getDuration: () => duration,
    isPlaying: () => isPlayingRef.current,
  }), [play, pause, seekTo, stepFrame, getPrimary, duration]);

  // ── Video event handlers (on primary only) ─────────────────────────────────

  const onTimeUpdate = useCallback(
    (e: React.SyntheticEvent<HTMLVideoElement>) => {
      if (isScrubbingRef.current) return;
      const t = e.currentTarget.currentTime;
      setCurrentTime(t);
      onTimeUpdateProp?.(t);
    },
    [onTimeUpdateProp],
  );

  const onLoadedMetadata = useCallback(
    (e: React.SyntheticEvent<HTMLVideoElement>) => {
      const vid = e.currentTarget;
      loadedCountRef.current += 1;

      // Use shortest duration as safe boundary
      if (vid.duration && isFinite(vid.duration)) {
        setDuration((prev) => {
          if (prev === 0) return vid.duration;
          return Math.min(prev, vid.duration);
        });
      }

      // Auto-play once all videos have loaded metadata
      if (autoPlay && loadedCountRef.current >= videoCountRef.current) {
        const currentSpeed = speedRef.current;
        for (const v of getAllVideos()) {
          v.playbackRate = currentSpeed;
          v.play().catch(() => {});
        }
        setIsPlaying(true);
      }
    },
    [autoPlay, getAllVideos],
  );

  const onEnded = useCallback(() => {
    setIsPlaying(false);
  }, []);

  // ── Scrub bar handlers ─────────────────────────────────────────────────────

  // Capture whether we were playing when scrub started
  const wasPlayingBeforeScrub = useRef(false);

  const onScrubStart = useCallback(() => {
    wasPlayingBeforeScrub.current = isPlayingRef.current;
    setIsScrubbing(true);
    // Pause all during scrub for smooth frame preview
    for (const vid of getAllVideos()) vid.pause();
  }, [getAllVideos]);

  const onScrubChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const time = parseFloat(e.target.value);
      setCurrentTime(time);
      syncAllToTime(time);
    },
    [syncAllToTime],
  );

  const onScrubEnd = useCallback(() => {
    setIsScrubbing(false);
    // Resume only if we were playing before the scrub started
    if (wasPlayingBeforeScrub.current) {
      const currentSpeed = speedRef.current;
      for (const vid of getAllVideos()) {
        vid.playbackRate = currentSpeed;
        vid.play().catch(() => {});
      }
      setIsPlaying(true);
    }
  }, [getAllVideos]);

  // ── Keyboard shortcuts (scoped to container) ───────────────────────────────
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    function handleKey(e: KeyboardEvent) {
      // Don't capture when typing in inputs
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      )
        return;

      switch (true) {
        case e.code === "Space": {
          e.preventDefault();
          e.stopPropagation();
          togglePlay();
          break;
        }
        case e.code === "ArrowLeft" && !e.shiftKey: {
          e.preventDefault();
          e.stopPropagation();
          skip(-5);
          break;
        }
        case e.code === "ArrowRight" && !e.shiftKey: {
          e.preventDefault();
          e.stopPropagation();
          skip(5);
          break;
        }
        case e.code === "Comma": {
          e.preventDefault();
          stepFrame(-1);
          break;
        }
        case e.code === "Period": {
          e.preventDefault();
          stepFrame(1);
          break;
        }
        case e.code === "BracketLeft": {
          e.preventDefault();
          changeSpeed(nextSpeed(speedRef.current, -1));
          break;
        }
        case e.code === "BracketRight": {
          e.preventDefault();
          changeSpeed(nextSpeed(speedRef.current, 1));
          break;
        }
        case e.code === "Home": {
          e.preventDefault();
          goToStart();
          break;
        }
        case e.code === "End": {
          e.preventDefault();
          goToEnd();
          break;
        }
      }
    }

    el.addEventListener("keydown", handleKey);
    return () => el.removeEventListener("keydown", handleKey);
  }, [togglePlay, skip, stepFrame, changeSpeed, goToStart, goToEnd]);

  // ── Register video ref ─────────────────────────────────────────────────────
  const setVideoRef = useCallback(
    (name: string) => (el: HTMLVideoElement | null) => {
      if (el) {
        videoRefs.current.set(name, el);
        // Apply current speed to newly mounted elements
        el.playbackRate = speedRef.current;
      } else {
        videoRefs.current.delete(name);
      }
    },
    [], // Stable — uses ref for speed
  );

  // ── Visibility logic ──────────────────────────────────────────────────────
  const isVisible = useCallback(
    (name: string) => {
      if (gridView) return visibleCameras.has(name);
      if (selectedCamera) return name === selectedCamera;
      return name === primaryName;
    },
    [gridView, visibleCameras, selectedCamera, primaryName],
  );

  // ── Render ─────────────────────────────────────────────────────────────────

  if (videos.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-full text-muted-foreground gap-2">
        <Film className="size-10 opacity-40" />
        <span className="text-sm">No videos available</span>
      </div>
    );
  }

  const visibleGridCount = gridView
    ? videos.filter((v) => visibleCameras.has(v.name)).length
    : 1;
  const effectiveCols = gridView
    ? Math.min(gridCols, Math.max(visibleGridCount, 1))
    : 1;
  const gridColsClass =
    effectiveCols === 1
      ? "grid-cols-1"
      : effectiveCols === 3
        ? "grid-cols-3"
        : effectiveCols === 4
          ? "grid-cols-4"
          : "grid-cols-2";
  const gridRows =
    gridView && videos.length > 1
      ? Math.ceil(Math.max(visibleGridCount, 1) / effectiveCols)
      : 1;

  const progress = duration > 0 ? (currentTime / duration) * 100 : 0;

  return (
    <div
      ref={containerRef}
      tabIndex={0}
      className={cn(
        "flex flex-col gap-2 w-full outline-none focus:ring-0",
        className,
      )}
    >
      {/* Camera selector + grid toggle */}
      <div className="flex items-center gap-1.5 flex-wrap flex-shrink-0">
        {videos.length > 1 && showCameraFilter && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[10px] uppercase tracking-wider text-muted-foreground ml-2">
              Show
            </span>
            {videos.map((vid) => {
              const active = visibleCameras.has(vid.name);
              return (
                <Button
                  key={`vis-${vid.name}`}
                  variant={active ? "default" : "outline"}
                  size="sm"
                  className="h-6 text-[10px] px-2"
                  onClick={() => {
                    setVisibleCameras((prev) => {
                      const next = new Set(prev);
                      if (next.has(vid.name)) {
                        if (next.size === 1) return next;
                        next.delete(vid.name);
                      } else {
                        next.add(vid.name);
                      }
                      return next;
                    });
                  }}
                >
                  {vid.name}
                </Button>
              );
            })}
          </div>
        )}
        {videos.length > 1 && (
          <Button
            variant={gridView ? "default" : "outline"}
            size="sm"
            className="h-7 text-xs px-2 ml-auto"
            onClick={() => setGridView(!gridView)}
          >
            <LayoutGrid className="size-3.5" />
          </Button>
        )}
      </div>

      {/* Video display — ALL videos are always mounted, hidden ones use display:none.
          This keeps refs valid and avoids re-fetch/re-decode on view switch. */}
      <div className="relative flex-1 min-h-0 overflow-hidden">
        <div
          className={cn(
            "h-full min-h-0",
            gridView && videos.length > 1 ? `grid ${gridColsClass} gap-2` : "",
          )}
          style={
            gridView && videos.length > 1
              ? { gridTemplateRows: `repeat(${gridRows}, minmax(0, 1fr))` }
              : undefined
          }
        >
        {videos.map((vid) => {
          const visible = isVisible(vid.name);
          return (
            <div
              key={`${vid.name}::${vid.url}`}
              className={cn("flex flex-col gap-1 min-h-0", !visible && "hidden")}
            >
              {gridView && videos.length > 1 && (
                <span className="text-[10px] font-medium text-muted-foreground uppercase tracking-wider">
                  {vid.name}
                </span>
              )}
              <video
                ref={setVideoRef(vid.name)}
                src={vid.url}
                preload="metadata"
                playsInline
                muted
                onTimeUpdate={
                  vid.name === primaryName ? onTimeUpdate : undefined
                }
                onLoadedMetadata={onLoadedMetadata}
                onEnded={vid.name === primaryName ? onEnded : undefined}
                onClick={togglePlay}
                className="w-full flex-1 min-h-0 rounded-lg object-contain bg-black/5 cursor-pointer aspect-video"
              />
            </div>
          );
        })}
        </div>
        {overlay}
      </div>

      {/* Transport controls */}
      <div className="flex flex-col gap-1.5">
        {/* Scrub bar */}
        <div className="group relative flex items-center gap-2">
          <span className="text-[10px] tabular-nums text-muted-foreground w-9 text-right shrink-0">
            {formatTime(currentTime)}
          </span>
          <div className="relative flex-1 h-5 flex items-center">
            {/* Track background */}
            <div className="absolute inset-x-0 h-1 rounded-full bg-muted" />
            {/* Progress fill */}
            <div
              className="absolute left-0 h-1 rounded-full bg-primary transition-[width] duration-75"
              style={{ width: `${progress}%` }}
            />
            {/* Native range input — invisible but functional */}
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
            {/* Thumb indicator */}
            <div
              className="absolute top-1/2 -translate-y-1/2 size-3 rounded-full bg-primary shadow-sm border border-primary-foreground/20 pointer-events-none transition-opacity opacity-0 group-hover:opacity-100"
              style={{ left: `calc(${progress}% - 6px)` }}
            />
          </div>
          <span className="text-[10px] tabular-nums text-muted-foreground w-9 shrink-0">
            {formatTime(duration)}
          </span>
        </div>

        {/* Buttons row */}
        <div className="flex items-center justify-center gap-1">
          {/* Left: speed */}
          <div className="flex items-center gap-1 mr-auto">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="sm"
                  className={cn(
                    "h-7 text-xs px-2 tabular-nums gap-1",
                    speed !== 1 && "text-primary font-semibold",
                  )}
                  onClick={() => changeSpeed(nextSpeed(speed, 1))}
                >
                  <Gauge className="size-3" />
                  {speed}x
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top">
                <p className="text-xs">
                  Playback speed ·{" "}
                  <kbd className="font-mono text-[10px]">[</kbd> slower{" "}
                  <kbd className="font-mono text-[10px]">]</kbd> faster
                </p>
              </TooltipContent>
            </Tooltip>
          </div>

          {/* Center: transport */}
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="size-7"
                onClick={goToStart}
              >
                <ChevronFirst className="size-4" />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="top">
              <span className="text-xs">
                Start · <kbd className="font-mono text-[10px]">Home</kbd>
              </span>
            </TooltipContent>
          </Tooltip>

          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="size-7"
                onClick={() => stepFrame(-1)}
              >
                <SkipBack className="size-3.5" />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="top">
              <span className="text-xs">
                Frame back ·{" "}
                <kbd className="font-mono text-[10px]">,</kbd>
              </span>
            </TooltipContent>
          </Tooltip>

          <Button
            variant="outline"
            size="icon"
            className="size-8"
            onClick={togglePlay}
          >
            {isPlaying ? (
              <Pause className="size-4" />
            ) : (
              <Play className="size-4 ml-0.5" />
            )}
          </Button>

          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="size-7"
                onClick={() => stepFrame(1)}
              >
                <SkipForward className="size-3.5" />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="top">
              <span className="text-xs">
                Frame forward ·{" "}
                <kbd className="font-mono text-[10px]">.</kbd>
              </span>
            </TooltipContent>
          </Tooltip>

          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="size-7"
                onClick={goToEnd}
              >
                <ChevronLast className="size-4" />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="top">
              <span className="text-xs">
                End · <kbd className="font-mono text-[10px]">End</kbd>
              </span>
            </TooltipContent>
          </Tooltip>

          {/* Right: extra controls slot */}
          <div className="flex items-center gap-1 ml-auto">
            {extraControls}
          </div>
        </div>
      </div>
    </div>
  );
});
