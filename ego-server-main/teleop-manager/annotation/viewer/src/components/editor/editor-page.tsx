// Editor page: full-page NLE-style timeline editor for local annotation viewer.
//
// Loads episode data from local server API, normalizes segments,
// and displays camera videos via SyncVideoPlayer with timeline editing.

import { useEffect, useMemo, useRef, useCallback, useState } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import {
  SyncVideoPlayer,
  type VideoPlayerHandle,
  type VideoSource,
} from "@/components/video/sync-video-player";
import { normalizeSegments } from "@/lib/normalize-segments";
import { hashColor } from "@/lib/color-utils";
import { useTimelineStore, type EditorSegment } from "@/stores/timeline-store";
import { useViewerStore } from "@/stores/viewer-store";
import { useTimelineShortcuts } from "@/hooks/use-timeline-shortcuts";
import { useLocalSave } from "@/hooks/use-local-save";
import { SegmentBar } from "@/components/timeline/segment-bar";
import { TimelineToolbar } from "@/components/timeline/timeline-toolbar";
import { SaveIndicator } from "@/components/timeline/save-indicator";
import { EditorSidebar } from "./editor-sidebar";
import { Film, PanelRightOpen } from "lucide-react";
import type { VocabularyLabel } from "@/lib/types";

export function EditorPage() {
  const playerRef = useRef<VideoPlayerHandle>(null);
  const currentEpisodeId = useViewerStore((s) => s.currentEpisodeId);
  const episodes = useViewerStore((s) => s.episodes);
  const isLoading = useViewerStore((s) => s.isLoading);
  const currentContext = useViewerStore((s) => s.currentContext);
  const currentVocabulary = useViewerStore((s) => s.currentVocabulary);
  const currentSegments = useViewerStore((s) => s.currentSegments);
  const currentSummary = useViewerStore((s) => s.currentSummary);
  const selectEpisode = useViewerStore((s) => s.selectEpisode);
  const setLoading = useViewerStore((s) => s.setLoading);
  const setEpisodeData = useViewerStore((s) => s.setEpisodeData);

  // ── Load episode data when selection changes ──

  useEffect(() => {
    if (!currentEpisodeId) return;

    let cancelled = false;
    setLoading(true);

    fetch(`/api/episodes/${encodeURIComponent(currentEpisodeId)}`)
      .then((res) => {
        if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
        return res.json();
      })
      .then((data) => {
        if (cancelled) return;
        setEpisodeData({
          context: data.context,
          vocabulary: data.vocabulary ?? [],
          segments: data.segments ?? [],
          summary: data.summary,
        });
      })
      .catch((err) => {
        if (cancelled) return;
        console.error("Failed to load episode:", err);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [currentEpisodeId, setLoading, setEpisodeData]);

  // ── Normalize segments and initialize store ──

  const initEditor = useTimelineStore((s) => s.initEditor);

  const normalizedSegments = useMemo(() => {
    if (!currentSegments || currentSegments.length === 0) return null;
    return normalizeSegments(currentSegments, currentVocabulary);
  }, [currentSegments, currentVocabulary]);

  useEffect(() => {
    if (!currentEpisodeId || !normalizedSegments) return;

    const totalFrames =
      normalizedSegments.length > 0
        ? normalizedSegments[normalizedSegments.length - 1]!.end_frame + 1
        : currentContext?.frame_count ?? 0;

    initEditor(
      currentEpisodeId,
      normalizedSegments,
      totalFrames,
      currentContext?.fps ?? 30,
      0,
    );
  }, [currentEpisodeId, normalizedSegments, currentContext, initEditor]);

  // ── Camera videos ──

  const videos = useMemo<VideoSource[]>(() => {
    if (!currentContext?.video_paths) return [];
    return Object.entries(currentContext.video_paths).map(([name, path]) => ({
      name,
      url: `/videos?path=${encodeURIComponent(path)}`,
    }));
  }, [currentContext]);

  // ── Bidirectional sync ──

  const onVideoTimeUpdate = useCallback((time: number) => {
    const currentFps = useTimelineStore.getState().fps || 30;
    const frame = Math.round(time * currentFps);
    useTimelineStore.getState().setPlayheadFrame(frame);
  }, []);

  const onSeekToFrame = useCallback((frame: number) => {
    const currentFps = useTimelineStore.getState().fps || 30;
    playerRef.current?.seekToFrame(frame, currentFps);
  }, []);

  // ── Keyboard shortcuts ──

  useTimelineShortcuts(playerRef);

  // ── Playback speed ──

  const [playbackSpeed, setPlaybackSpeed] = useState(1);
  const handleSpeedChange = useCallback((newSpeed: number) => {
    setPlaybackSpeed(newSpeed);
  }, []);

  const handlePause = useCallback(() => {
    playerRef.current?.pause();
  }, []);

  // ── Auto-save ──

  const saveStatus = useLocalSave(currentEpisodeId);

  // ── Sidebar toggle ──

  const [sidebarOpen, setSidebarOpen] = useState(true);
  const toggleSidebar = useCallback(() => {
    setSidebarOpen((prev) => !prev);
  }, []);

  // ── Unsaved changes warning ──

  useEffect(() => {
    const handler = (e: BeforeUnloadEvent) => {
      if (useTimelineStore.getState().isDirty) {
        e.preventDefault();
      }
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, []);

  // ── Video overlay badge ──

  const playheadFrame = useTimelineStore((s) => s.playheadFrame);
  const segments = useTimelineStore((s) => s.segments);

  const currentSegment = useMemo<EditorSegment | null>(() => {
    for (const seg of segments) {
      if (seg.start_frame <= playheadFrame && playheadFrame <= seg.end_frame) {
        return seg;
      }
    }
    return null;
  }, [segments, playheadFrame]);

  const currentSegmentColor = useMemo(() => {
    if (!currentSegment) return null;
    const label = currentVocabulary.find(
      (l) => l.id === currentSegment.label || l.name === currentSegment.label,
    );
    return label?.color || hashColor(currentSegment.label_text || currentSegment.label);
  }, [currentSegment, currentVocabulary]);

  // ── Download handler ──

  const handleDownload = useCallback(() => {
    const store = useTimelineStore.getState();
    const blob = new Blob(
      [JSON.stringify(store.segments, null, 2)],
      { type: "application/json" },
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `10_segments_edited_${currentEpisodeId ?? "unknown"}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }, [currentEpisodeId]);

  // ── Episode selection handler ──

  const handleSelectEpisode = useCallback(
    (id: string) => {
      selectEpisode(id);
    },
    [selectEpisode],
  );

  // ── Loading ──

  if (!currentEpisodeId) {
    return (
      <div className="flex items-center justify-center h-full text-muted-foreground">
        <p className="text-[13px]">Select an episode from the sidebar</p>
      </div>
    );
  }

  if (isLoading) {
    return <EditorSkeleton />;
  }

  return (
    <div className="flex gap-4 h-full">
      {/* Left: main content column */}
      <div className="flex-1 min-w-0 flex flex-col gap-3">
        {/* Header */}
        <div className="flex items-center justify-end gap-2 flex-shrink-0">
          {!sidebarOpen && <SaveIndicator status={saveStatus} />}
          {!sidebarOpen && (
            <Button
              variant="ghost"
              size="sm"
              onClick={toggleSidebar}
              className="h-7 px-2"
              aria-label="Open sidebar"
              title="Open sidebar"
            >
              <PanelRightOpen className="size-4" />
            </Button>
          )}
        </div>

        {/* Video player */}
        <div className="flex-1 min-h-0">
          {videos.length > 0 ? (
            <SyncVideoPlayer
              ref={playerRef}
              videos={videos}
              defaultSpeed={1}
              className="h-full"
              onTimeUpdate={onVideoTimeUpdate}
              overlay={
                currentSegment ? (
                  <div className="absolute top-2 left-2 z-20 bg-black/60 backdrop-blur-sm text-white text-[10px] font-medium px-2 py-0.5 rounded-full flex items-center gap-1.5 pointer-events-none">
                    <div
                      className="size-2 rounded-full shrink-0"
                      style={{ backgroundColor: currentSegmentColor ?? "#bab0ac" }}
                    />
                    {currentSegment.label_text}
                  </div>
                ) : undefined
              }
            />
          ) : (
            <div className="flex flex-col items-center justify-center h-full text-muted-foreground gap-2 bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl">
              <Film className="size-10 opacity-40" />
              <span className="text-[13px]">No camera videos available</span>
            </div>
          )}
        </div>

        {/* Timeline toolbar + segment bar */}
        <div className="h-[140px] flex-shrink-0 bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl overflow-hidden flex flex-col">
          <TimelineToolbar
            currentSpeed={playbackSpeed}
            onSpeedChange={handleSpeedChange}
            onPause={handlePause}
          />
          <div className="flex-1 p-3">
            <SegmentBar
              labels={currentVocabulary}
              onSeekToFrame={onSeekToFrame}
            />
          </div>
        </div>
      </div>

      {/* Right: sidebar */}
      {sidebarOpen && (
        <EditorSidebar
          labels={currentVocabulary}
          episodes={episodes}
          currentEpisodeId={currentEpisodeId}
          onSelectEpisode={handleSelectEpisode}
          summary={currentSummary}
          saveStatus={saveStatus}
          onToggleSidebar={toggleSidebar}
          onDownload={handleDownload}
        />
      )}
    </div>
  );
}

function EditorSkeleton() {
  return (
    <div className="flex gap-4 h-full">
      <div className="flex-1 min-w-0 flex flex-col gap-3">
        <Skeleton className="h-8 w-48 rounded-lg self-end flex-shrink-0" />
        <Skeleton className="flex-1 min-h-0 rounded-xl" />
        <Skeleton className="h-[140px] flex-shrink-0 rounded-xl" />
      </div>
      <Skeleton className="w-[340px] flex-shrink-0 rounded-xl" />
    </div>
  );
}
