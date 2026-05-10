// Container component for the ego segment editor.
// Wires video events to the store, renders all sub-components,
// and manages the shortcuts overlay.

import { useEffect, useRef, useState, useCallback, type RefObject } from "react";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";
import { useSegmentEditorShortcuts } from "@/hooks/use-segment-editor-shortcuts";
import { ScrubBar } from "./scrub-bar";
import { Filmstrip, type FilmstripHandle } from "./filmstrip";
import { TimelineTrack } from "./timeline-track";
import { TransportBar } from "./transport-bar";
import { MarkControls } from "./mark-controls";
import { SegmentShortcutsOverlay } from "./shortcuts-overlay";

interface SegmentEditorProps {
  videoRef: RefObject<HTMLVideoElement | null>;
  filmstripRef: RefObject<FilmstripHandle | null>;
  videoUrl: string;
  episodeId: string;
  duration: number;
  datasetApproved: boolean;
  onExtract: () => void;
  extractPending: boolean;
}

export function SegmentEditor({
  videoRef,
  filmstripRef,
  videoUrl,
  episodeId,
  duration: initialDuration,
  datasetApproved,
  onExtract,
  extractPending,
}: SegmentEditorProps) {
  const [showShortcuts, setShowShortcuts] = useState(false);

  const initEditor = useSegmentEditorStore((s) => s.initEditor);
  const setCurrentTime = useSegmentEditorStore((s) => s.setCurrentTime);
  const setDuration = useSegmentEditorStore((s) => s.setDuration);
  const setIsPlaying = useSegmentEditorStore((s) => s.setIsPlaying);
  const setSpeed = useSegmentEditorStore((s) => s.setSpeed);

  const toggleShortcuts = useCallback(
    () => setShowShortcuts((p) => !p),
    [],
  );

  // Init store when episodeId changes
  useEffect(() => {
    initEditor(episodeId, initialDuration);
  }, [episodeId, initialDuration, initEditor]);

  // Wire video events to store
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    const onTimeUpdate = () => setCurrentTime(video.currentTime);
    const onLoadedMetadata = () => {
      setDuration(video.duration);
      // Apply store speed and restore saved playhead position
      const store = useSegmentEditorStore.getState();
      video.playbackRate = store.speed;
      if (store.currentTime > 0 && store.currentTime < video.duration) {
        video.currentTime = store.currentTime;
      }
    };
    const onPlay = () => setIsPlaying(true);
    const onPause = () => setIsPlaying(false);
    const onEnded = () => setIsPlaying(false);
    const onRateChange = () => setSpeed(video.playbackRate);

    video.addEventListener("timeupdate", onTimeUpdate);
    video.addEventListener("loadedmetadata", onLoadedMetadata);
    video.addEventListener("play", onPlay);
    video.addEventListener("pause", onPause);
    video.addEventListener("ended", onEnded);
    video.addEventListener("ratechange", onRateChange);

    // If already loaded, sync duration
    if (video.duration && !isNaN(video.duration)) {
      setDuration(video.duration);
    }

    return () => {
      video.removeEventListener("timeupdate", onTimeUpdate);
      video.removeEventListener("loadedmetadata", onLoadedMetadata);
      video.removeEventListener("play", onPlay);
      video.removeEventListener("pause", onPause);
      video.removeEventListener("ended", onEnded);
      video.removeEventListener("ratechange", onRateChange);
    };
  }, [videoRef, videoUrl, setCurrentTime, setDuration, setIsPlaying, setSpeed]);

  // Keyboard shortcuts
  useSegmentEditorShortcuts(videoRef, toggleShortcuts);

  // getNearestFrame callback for scrub bar
  const getNearestFrame = useCallback(
    (time: number) => filmstripRef.current?.getNearestFrame(time) ?? null,
    [],
  );

  return (
    <div className="flex flex-col gap-2">
      <ScrubBar videoRef={videoRef} getNearestFrame={getNearestFrame} />
      <Filmstrip ref={filmstripRef} videoUrl={videoUrl} videoRef={videoRef} />
      <TimelineTrack videoRef={videoRef} />
      <div className="flex items-center justify-between gap-2">
        <TransportBar videoRef={videoRef} />
      </div>
      <MarkControls
        videoRef={videoRef}
        onToggleShortcuts={toggleShortcuts}
      />

      {showShortcuts && (
        <SegmentShortcutsOverlay onClose={() => setShowShortcuts(false)} />
      )}
    </div>
  );
}

// Re-export for page to use
export { SegmentCardList } from "./segment-card-list";
export type { FilmstripHandle } from "./filmstrip";
