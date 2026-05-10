// Ego episode review page: video player with segment editor, episode details.
// Supports ?queue=1 mode for sequential review workflow.

import { useState, useRef, useEffect, useCallback } from "react";
import { useParams, Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, CheckCircle, Loader2, Download, SkipForward, CheckCircle2, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useQueryClient } from "@tanstack/react-query";
import {
  useEgoEpisode,
  useEgoDataset,
  useUpdateEgoDataset,
  useEgoPresignedUrl,
  useEgoEpisodes,
  useExtractSegments,
  useRejectEpisode,
  useReviewQueue,
  useSegmentOutputPresign,
  egoKeys,
} from "@/lib/api/ego";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { useKeyboardShortcut } from "@/hooks/use-keyboard-shortcut";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";
import { SegmentCardList } from "@/components/ego/segment-editor/segment-editor";
import type { FilmstripHandle } from "@/components/ego/segment-editor/filmstrip";
import { EgoVideoWorkstation } from "@/components/ego/ego-video-workstation";
import { QcStatsCard } from "@/components/ego/qc-stats-card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "sonner";

// ---- Helpers ----

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function formatBytes(bytes: number): string {
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}

// ---- Page ----

const QUEUE_STORAGE_KEY = "ego-review-current";

export function EgoEpisodeReviewPage() {
  const { episodeId } = useParams<{ episodeId: string }>();
  const [searchParams] = useSearchParams();
  const isQueueMode = searchParams.get("queue") === "1";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  // ---- Core episode data ----
  const episodeQuery = useEgoEpisode(episodeId ?? null, {
    refetchInterval: (query) => {
      const ep = query.state.data;
      if (ep && ep.proxy_status !== "ready" && ep.proxy_status !== "failed") {
        return 5_000;
      }
      return false;
    },
  });
  const episode = episodeQuery.data;

  const datasetQuery = useEgoDataset(episode?.dataset_id ?? null);
  const datasetApproved = isQueueMode || datasetQuery.data?.status === "approved";
  const updateDataset = useUpdateEgoDataset(episode?.dataset_id ?? null);
  const isLoading = episodeQuery.isLoading;
  const isPlaceholderData = episodeQuery.isPlaceholderData;

  const extractSegments = useExtractSegments(episodeId ?? "");
  const rejectEpisode = useRejectEpisode(episodeId ?? "");
  const [rejectNotes, setRejectNotes] = useState("");
  const [rejectOpen, setRejectOpen] = useState(false);
  const [overlaySegmentId, setOverlaySegmentId] = useState<string | null>(null);
  const overlayPresign = useSegmentOutputPresign(overlaySegmentId, "overlay", !!overlaySegmentId);

  // ---- Video ----
  const { data: presign, refetch: refetchPresign } = useEgoPresignedUrl(
    episode?.proxy_status === "ready" && episode?.proxy_video_key && episodeId
      ? episodeId
      : null,
    "proxy",
  );
  const rawDownloadQuery = useEgoPresignedUrl(
    !isQueueMode ? (episodeId ?? null) : null,
    "raw",
  );

  const [videoError, setVideoError] = useState<string | null>(null);
  const [videoLoading, setVideoLoading] = useState(true);
  const [videoRetryKey, setVideoRetryKey] = useState(0);
  const videoRef = useRef<HTMLVideoElement>(null);
  const filmstripRef = useRef<FilmstripHandle>(null);

  useEffect(() => {
    if (!presign?.url) return;
    const timer = setInterval(() => refetchPresign(), 45 * 60 * 1000);
    return () => clearInterval(timer);
  }, [presign?.url, refetchPresign]);

  // ---- Queue mode ----
  const queueQuery = useReviewQueue(isQueueMode ? undefined : null);
  const queue = queueQuery.data?.items ?? [];
  const queueTotal = queueQuery.data?.total ?? 0;

  // Persist current episode for queue resume
  useEffect(() => {
    if (isQueueMode && episodeId) {
      localStorage.setItem(QUEUE_STORAGE_KEY, episodeId);
    }
  }, [isQueueMode, episodeId]);

  const resetVideoState = useCallback(() => {
    setVideoError(null);
    setVideoLoading(true);
    setVideoRetryKey((k) => k + 1);
  }, []);

  const advanceToNext = useCallback(() => {
    if (!isQueueMode) return;
    const idx = queue.findIndex((ep) => ep.id === episodeId);
    const nextIdx = idx + 1;
    if (nextIdx < queue.length) {
      const nextId = queue[nextIdx]!.id;
      navigate(`/ego/episodes/${nextId}?queue=1`);
    } else {
      // Queue exhausted — refetch and check
      queryClient.invalidateQueries({ queryKey: egoKeys.reviewQueueAll });
      localStorage.removeItem(QUEUE_STORAGE_KEY);
      navigate("/ego?queue_done=1");
    }
    resetVideoState();
  }, [isQueueMode, queue, episodeId, navigate, queryClient, resetVideoState]);

  // ---- Navigation (dataset episodes in direct mode, queue in queue mode) ----
  const episodesQuery = useEgoEpisodes(!isQueueMode ? (episode?.dataset_id ?? null) : null);

  useBreadcrumb(
    isQueueMode
      ? [
          { label: "Ego Data", href: "/ego" },
          { label: "Review Queue" },
        ]
      : episode
        ? [
            { label: "Ego Data", href: "/ego" },
            { label: "Dataset", href: `/ego/${episode.dataset_id}` },
            { label: episode.session_name || episode.filename },
          ]
        : [{ label: "Ego Data", href: "/ego" }],
  );

  const handleEscape = useCallback(() => {
    const store = useSegmentEditorStore.getState();
    if (store.markStart !== null || store.selectedIndex !== null) return;
    if (isQueueMode) {
      navigate("/ego");
    } else if (episode) {
      navigate(`/ego/${episode.dataset_id}`);
    }
  }, [episode, navigate, isQueueMode]);

  useKeyboardShortcut("Escape", handleEscape);

  useKeyboardShortcut("[", () => {
    if (isQueueMode) {
      const idx = queue.findIndex((ep) => ep.id === episodeId);
      if (idx > 0) navigate(`/ego/episodes/${queue[idx - 1]!.id}?queue=1`);
    } else {
      const episodes = episodesQuery.data;
      if (!episodes?.length || !episode) return;
      const idx = episodes.findIndex((e) => e.id === episode.id);
      if (idx > 0) navigate(`/ego/episodes/${episodes[idx - 1]!.id}`);
    }
  }, { enabled: isQueueMode ? queue.length > 1 : (!!episode && (episodesQuery.data?.length ?? 0) > 1) });

  useKeyboardShortcut("]", () => {
    if (isQueueMode) {
      const idx = queue.findIndex((ep) => ep.id === episodeId);
      if (idx >= 0 && idx < queue.length - 1) navigate(`/ego/episodes/${queue[idx + 1]!.id}?queue=1`);
    } else {
      const episodes = episodesQuery.data;
      if (!episodes?.length || !episode) return;
      const idx = episodes.findIndex((e) => e.id === episode.id);
      if (idx >= 0 && idx < episodes.length - 1) navigate(`/ego/episodes/${episodes[idx + 1]!.id}`);
    }
  }, { enabled: isQueueMode ? queue.length > 1 : (!!episode && (episodesQuery.data?.length ?? 0) > 1) });

  // ---- Extract ----
  const handleExtract = useCallback(() => {
    const payload = useSegmentEditorStore.getState().getExtractPayload();
    if (payload.length === 0) return;

    extractSegments.mutate(
      { intervals: payload },
      {
        onSuccess: () => {
          useSegmentEditorStore.getState().clearSegments();
          if (episodeId) {
            localStorage.removeItem(`ego-draft-${episodeId}`);
          }
          if (isQueueMode) {
            toast.success(`Extracting ${payload.length} segment${payload.length !== 1 ? "s" : ""} — advancing`);
            queryClient.invalidateQueries({ queryKey: egoKeys.reviewQueueAll });
            advanceToNext();
          } else {
            toast.success(`Extracting ${payload.length} segment${payload.length !== 1 ? "s" : ""}`);
          }
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }, [extractSegments, episodeId, isQueueMode, advanceToNext, queryClient]);

  const handleReject = useCallback(() => {
    rejectEpisode.mutate(
      { notes: rejectNotes || undefined },
      {
        onSuccess: () => {
          setRejectOpen(false);
          setRejectNotes("");
          if (isQueueMode) {
            toast.success("Episode rejected — advancing");
            advanceToNext();
          } else {
            toast.success("Episode rejected");
            if (episode) navigate(`/ego/${episode.dataset_id}`);
          }
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }, [rejectEpisode, rejectNotes, isQueueMode, advanceToNext, episode, navigate]);

  // ---- Queue empty state ----
  if (isQueueMode && !episodeId && !queueQuery.isLoading && queueTotal === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-[60vh] gap-4 text-muted-foreground">
        <CheckCircle2 className="size-12 opacity-40" />
        <p className="text-lg font-medium">All caught up!</p>
        <p className="text-sm">No episodes need segments right now.</p>
        <Button variant="outline" onClick={() => navigate("/ego")}>
          Back to datasets
        </Button>
      </div>
    );
  }

  // ---- Loading ----
  if (isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-80" />
        <div className="grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
          <Skeleton className="h-[400px]" />
          <Skeleton className="h-[400px]" />
        </div>
      </div>
    );
  }

  if (!episode) {
    return (
      <div className="flex flex-col items-center justify-center h-[50vh] gap-3 text-muted-foreground">
        <span>Episode not found.</span>
        <Button variant="outline" asChild>
          <Link to="/ego"><ArrowLeft className="size-4" /> Back</Link>
        </Button>
      </div>
    );
  }

  const hasVideo = presign?.url && !videoError;

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center gap-3 flex-wrap">
        <Button variant="ghost" size="sm" asChild>
          <Link to={isQueueMode ? "/ego" : `/ego/${episode.dataset_id}`}>
            <ArrowLeft className="size-4" />
            {isQueueMode ? "Datasets" : "Back"}
          </Link>
        </Button>
        <h1 className="text-lg font-serif font-bold">
          {episode.session_name || episode.filename}
        </h1>

        {isQueueMode ? (
          <Badge variant="secondary" className="tabular-nums">
            {queueTotal} remaining
          </Badge>
        ) : (
          <Badge variant="outline" className="capitalize">
            {episode.status}
          </Badge>
        )}

        {episode.qc_status === "passed" && (
          <Badge variant="default" className="bg-emerald-600">QC Passed</Badge>
        )}
        {episode.qc_status === "rejected" && (
          <Badge variant="destructive" title={episode.qc_notes ?? undefined}>QC Rejected</Badge>
        )}

        <div className="flex items-center gap-2 ml-auto">
          {isQueueMode && (
            <Button size="sm" variant="outline" onClick={advanceToNext}>
              <SkipForward className="size-4" />
              Skip
            </Button>
          )}
          {!isQueueMode && !datasetApproved && episode?.dataset_id && (
            <Button
              variant="highlight"
              size="sm"
              onClick={() =>
                updateDataset.mutate(
                  { status: "approved" },
                  {
                    onSuccess: () => toast.success("Dataset approved for processing"),
                    onError: (e) => toast.error(e.message),
                  }
                )
              }
              disabled={updateDataset.isPending}
            >
              {updateDataset.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <CheckCircle className="size-4" />
              )}
              Approve dataset
            </Button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
        {/* Left column: video + segment editor */}
        {episodeId && (
          <EgoVideoWorkstation
            episodeId={episodeId}
            episode={episode}
            presignedUrl={presign?.url ?? null}
            rawDownloadUrl={rawDownloadQuery.data?.url}
            overlayUrl={overlayPresign.data?.url ?? null}
            onClearOverlay={overlaySegmentId ? () => setOverlaySegmentId(null) : undefined}
            videoError={videoError}
            videoLoading={videoLoading}
            videoRetryKey={videoRetryKey}
            onVideoError={() => {
              setVideoLoading(false);
              setVideoError("Video failed to load - the file may be corrupt or the URL may have expired.");
            }}
            onVideoCanPlay={() => setVideoLoading(false)}
            onRetry={() => {
              resetVideoState();
              refetchPresign();
            }}
            videoRef={videoRef}
            filmstripRef={filmstripRef}
            datasetApproved={datasetApproved}
            onExtract={handleExtract}
            extractPending={extractSegments.isPending}
          />
        )}

        {/* Right column: segment card list + processing + details */}
        <div className="space-y-4">
          {isPlaceholderData ? (
            <div className="space-y-4">
              <Skeleton className="h-[200px] w-full rounded-lg" />
              <Skeleton className="h-[120px] w-full rounded-lg" />
              <Skeleton className="h-[100px] w-full rounded-lg" />
              <Skeleton className="h-[180px] w-full rounded-lg" />
            </div>
          ) : (
            <>
              {/* Draft segment cards */}
              {hasVideo && episodeId && (
                <Card>
                  <CardHeader className="pb-3">
                    <div className="flex items-center justify-between">
                      <CardTitle className="text-sm">Draft Segments</CardTitle>
                      {isQueueMode && (
                        <Button
                          size="sm"
                          variant="highlight"
                          onClick={handleExtract}
                          disabled={extractSegments.isPending}
                        >
                          {extractSegments.isPending ? (
                            <Loader2 className="size-4 animate-spin" />
                          ) : (
                            <Download className="size-4" />
                          )}
                          Extract & Next
                        </Button>
                      )}
                    </div>
                  </CardHeader>
                  <CardContent>
                    <SegmentCardList
                      videoRef={videoRef}
                      filmstripRef={filmstripRef}
                      datasetApproved={datasetApproved}
                      onExtract={handleExtract}
                      extractPending={extractSegments.isPending}
                    />
                  </CardContent>
                </Card>
              )}

              {/* QC quality stats + reject */}
              <QcStatsCard episode={episode} />
              {episode.qc_status === "pending" && (
                <Dialog open={rejectOpen} onOpenChange={setRejectOpen}>
                  <DialogTrigger asChild>
                    <Button
                      size="sm"
                      variant="destructive"
                      className="w-full"
                      disabled={rejectEpisode.isPending}
                    >
                      {rejectEpisode.isPending ? (
                        <Loader2 className="size-4 animate-spin" />
                      ) : (
                        <XCircle className="size-4" />
                      )}
                      Reject Episode
                    </Button>
                  </DialogTrigger>
                  <DialogContent className="sm:max-w-sm">
                    <DialogHeader>
                      <DialogTitle>Reject episode</DialogTitle>
                      <DialogDescription>
                        This episode will be marked as rejected and removed from the review queue.
                      </DialogDescription>
                    </DialogHeader>
                    <Textarea
                      placeholder="Reason (optional)"
                      value={rejectNotes}
                      onChange={(e) => setRejectNotes(e.target.value)}
                      rows={2}
                    />
                    <DialogFooter>
                      <Button size="sm" variant="outline" onClick={() => setRejectOpen(false)}>
                        Cancel
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        onClick={handleReject}
                        disabled={rejectEpisode.isPending}
                      >
                        {rejectEpisode.isPending ? (
                          <Loader2 className="size-4 animate-spin" />
                        ) : (
                          "Reject"
                        )}
                      </Button>
                    </DialogFooter>
                  </DialogContent>
                </Dialog>
              )}

              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="text-sm">Episode Details</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">Duration</span>
                      <span>{formatDuration(episode.duration_s)}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">Frames</span>
                      <span>{episode.frame_count.toLocaleString()}</span>
                    </div>
                    {episode.resolution_w && episode.resolution_h && (
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">Resolution</span>
                        <span>{episode.resolution_w}x{episode.resolution_h}</span>
                      </div>
                    )}
                    {episode.fps && (
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">FPS</span>
                        <span>{episode.fps}</span>
                      </div>
                    )}
                    {!isQueueMode && (
                      <>
                        {episode.file_size_bytes && (
                          <div className="flex justify-between">
                            <span className="text-muted-foreground">File Size</span>
                            <span>{formatBytes(episode.file_size_bytes)}</span>
                          </div>
                        )}
                        {episode.camera_serial && (
                          <div className="flex justify-between">
                            <span className="text-muted-foreground">Camera</span>
                            <span className="font-mono text-xs">{episode.camera_serial}</span>
                          </div>
                        )}
                        {typeof episode.rgb_codec === "number" && (
                          <div className="flex justify-between">
                            <span className="text-muted-foreground">RGB Codec</span>
                            <span>{episode.rgb_codec}</span>
                          </div>
                        )}
                        {typeof episode.depth_codec === "number" && (
                          <div className="flex justify-between">
                            <span className="text-muted-foreground">Depth Codec</span>
                            <span>{episode.depth_codec}</span>
                          </div>
                        )}
                        <div className="flex justify-between">
                          <span className="text-muted-foreground">Depth</span>
                          <span>{episode.has_depth ? "Yes" : "No"}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-muted-foreground">IMU</span>
                          <span>{episode.has_imu ? "Yes" : "No"}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-muted-foreground">Browser Video</span>
                          <span>
                            {episode.proxy_status === "ready"
                              ? "Available"
                              : episode.proxy_status === "failed"
                                ? "Failed"
                                : "Pending"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-muted-foreground">Proxy Status</span>
                          <span className="capitalize">{episode.proxy_status}</span>
                        </div>
                        {episode.recorded_at && (
                          <div className="flex justify-between col-span-2">
                            <span className="text-muted-foreground">Recorded</span>
                            <span>{new Date(episode.recorded_at).toLocaleString()}</span>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </CardContent>
              </Card>
            </>
          )}
        </div>
      </div>

      {/* Keyboard hints */}
      <div className="flex items-center justify-center gap-4 text-xs text-muted-foreground border-t border-border pt-3 flex-wrap">
        {isQueueMode ? (
          queue.length > 1 && (
            <>
              <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">[</kbd> Prev</span>
              <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">]</kbd> Next</span>
            </>
          )
        ) : (
          (episodesQuery.data?.length ?? 0) > 1 && (
            <>
              <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">[</kbd> Prev</span>
              <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">]</kbd> Next</span>
            </>
          )
        )}
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">Esc</kbd> Back</span>
      </div>
    </div>
  );
}
