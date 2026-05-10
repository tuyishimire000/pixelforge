// Standalone ego segment review page.
// No sidebar, no dashboard chrome — just video + segment editor.
// Auto-claims episodes, tracks reviewer progress.

import { useState, useRef, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import {
  Loader2,
  CheckCircle2,
  XCircle,
  LogOut,
  Save,
  SkipForward,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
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

import { useAuth } from "@/providers/auth-provider";
import { useSegmentEditorStore } from "@/stores/segment-editor-store";
import { SegmentEditor } from "@/components/ego/segment-editor/segment-editor";
import type { FilmstripHandle } from "@/components/ego/segment-editor/filmstrip";
import type { EgoEpisode } from "@/lib/types";
import {
  useClaimEpisode,
  usePreClaimEpisode,
  useSaveReviewSegments,
  useRejectReviewEpisode,
  useMyReviewProgress,
  type ClaimResponse,
} from "@/lib/api/ego";

// ---- Page ----

export function EgoSegmentReviewPage() {
  const navigate = useNavigate();
  const { user } = useAuth();

  // ---- Claim state ----
  const [episode, setEpisode] = useState<EgoEpisode | null>(null);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [remaining, setRemaining] = useState(0);
  const [claimLoading, setClaimLoading] = useState(true);
  const [queueEmpty, setQueueEmpty] = useState(false);

  // ---- Video state ----
  const [videoError, setVideoError] = useState<string | null>(null);
  const [videoLoading, setVideoLoading] = useState(true);
  const [videoRetryKey, setVideoRetryKey] = useState(0);
  const videoRef = useRef<HTMLVideoElement>(null);
  const filmstripRef = useRef<FilmstripHandle>(null);

  // ---- Reject dialog ----
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectNotes, setRejectNotes] = useState("");

  // ---- API hooks ----
  const claimMutation = useClaimEpisode();
  const preClaimMutation = usePreClaimEpisode();
  const saveMutation = useSaveReviewSegments();
  const rejectMutation = useRejectReviewEpisode();
  const progressQuery = useMyReviewProgress();
  const progress = progressQuery.data;

  // ---- Pre-claimed next episode (claimed in DB, video prefetching) ----
  const preClaimedRef = useRef<ClaimResponse | null>(null);
  const advancingRef = useRef(false);

  // Apply a claim response to the current view state
  const applyClaim = useCallback((data: ClaimResponse) => {
    if (data.episode) {
      setEpisode(data.episode);
      setVideoUrl(data.video_url);
      setRemaining(data.remaining);
      setQueueEmpty(false);
    } else {
      setEpisode(null);
      setVideoUrl(null);
      setRemaining(data.remaining);
      setQueueEmpty(true);
    }
    setVideoError(null);
    setVideoLoading(true);
    setVideoRetryKey((k) => k + 1);
    setClaimLoading(false);
  }, []);

  // Fire a pre-claim for the next episode + prefetch its video
  const firePreClaim = useCallback(() => {
    preClaimedRef.current = null;
    preClaimMutation.mutate(undefined, {
      onSuccess: (data: ClaimResponse) => {
        preClaimedRef.current = data;
        // Prefetch video bytes in browser idle time
        if (data.video_url && data.episode) {
          const id = data.episode.id;
          const existing = document.querySelector(`link[data-prefetch-ego="${id}"]`);
          if (!existing) {
            const link = document.createElement("link");
            link.rel = "prefetch";
            link.as = "video";
            link.href = data.video_url;
            link.dataset.prefetchEgo = id;
            document.head.appendChild(link);
          }
        }
      },
    });
  }, [preClaimMutation]);

  // Advance to next episode: use pre-claimed data if available, else claim fresh
  const advanceToNext = useCallback(() => {
    if (advancingRef.current) return;
    advancingRef.current = true;

    // Clean up any prefetch link for the pre-claimed episode
    const preClaimed = preClaimedRef.current;
    if (preClaimed?.episode) {
      document.querySelector(`link[data-prefetch-ego="${preClaimed.episode.id}"]`)?.remove();
    }

    // Use pre-claim only if it's a different episode — the claim query's
    // "already claimed by me" condition can return the current episode.
    if (preClaimed && preClaimed.episode?.id !== episode?.id) {
      preClaimedRef.current = null;
      advancingRef.current = false;
      applyClaim(preClaimed);
      // Immediately pre-claim the one after
      firePreClaim();
      return;
    }

    // No valid pre-claimed data — fall back to regular claim
    preClaimedRef.current = null;
    setClaimLoading(true);
    claimMutation.mutate(undefined, {
      onSuccess: (data: ClaimResponse) => {
        advancingRef.current = false;
        applyClaim(data);
        // Pre-claim the next one
        if (data.episode) firePreClaim();
      },
      onError: (err) => {
        advancingRef.current = false;
        toast.error(`Failed to claim episode: ${err.message}`);
        setClaimLoading(false);
      },
    });
  }, [applyClaim, firePreClaim, claimMutation, episode]);

  // Auto-claim on mount
  useEffect(() => {
    setClaimLoading(true);
    claimMutation.mutate(undefined, {
      onSuccess: (data: ClaimResponse) => {
        applyClaim(data);
        if (data.episode) firePreClaim();
      },
      onError: (err) => {
        toast.error(`Failed to claim episode: ${err.message}`);
        setClaimLoading(false);
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- Save segments ----
  const handleSave = useCallback(() => {
    if (!episode) return;
    const payload = useSegmentEditorStore.getState().getExtractPayload();
    if (payload.length === 0) {
      toast.error("Mark at least one segment before saving");
      return;
    }

    saveMutation.mutate(
      { episodeId: episode.id, intervals: payload },
      {
        onSuccess: (data) => {
          useSegmentEditorStore.getState().clearSegments();
          localStorage.removeItem(`ego-draft-${episode.id}`);
          toast.success(
            `Saved ${data.segments_created} segment${data.segments_created !== 1 ? "s" : ""}`,
          );
          advanceToNext();
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }, [episode, saveMutation, advanceToNext]);

  // ---- Reject episode ----
  const handleReject = useCallback(() => {
    if (!episode) return;

    rejectMutation.mutate(
      { episodeId: episode.id, notes: rejectNotes || undefined },
      {
        onSuccess: () => {
          useSegmentEditorStore.getState().clearSegments();
          localStorage.removeItem(`ego-draft-${episode.id}`);
          setRejectOpen(false);
          setRejectNotes("");
          toast.success("Episode rejected");
          advanceToNext();
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }, [episode, rejectMutation, rejectNotes, advanceToNext]);

  // ---- Skip (release claim, get next) ----
  const handleSkip = useCallback(() => {
    if (episode) {
      useSegmentEditorStore.getState().clearSegments();
      localStorage.removeItem(`ego-draft-${episode.id}`);
    }
    advanceToNext();
  }, [episode, advanceToNext]);

  // ---- Keyboard shortcuts ----
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      // Don't capture when typing in inputs
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      )
        return;

      if (e.key === "Escape") {
        navigate("/");
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [navigate]);

  // Clean up prefetch links on unmount
  useEffect(() => {
    return () => {
      document.querySelectorAll("link[data-prefetch-ego]").forEach((el) => el.remove());
    };
  }, []);

  const hasVideo = !!videoUrl && !videoError;
  const segmentCount = useSegmentEditorStore((s) => s.segments.length);

  // ---- Loading state ----
  if (claimLoading) {
    return (
      <div className="flex items-center justify-center h-screen bg-background">
        <div className="flex flex-col items-center gap-3 text-muted-foreground">
          <Loader2 className="size-8 animate-spin" />
          <span className="text-sm">Claiming next episode...</span>
        </div>
      </div>
    );
  }

  // ---- Queue empty ----
  if (queueEmpty) {
    return (
      <div className="flex items-center justify-center h-screen bg-background">
        <div className="flex flex-col items-center gap-4 text-center">
          <CheckCircle2 className="size-12 text-emerald-500 opacity-60" />
          <div>
            <p className="text-lg font-medium">All caught up!</p>
            <p className="text-sm text-muted-foreground mt-1">
              No episodes need segments right now.
            </p>
          </div>
          {progress && progress.total_reviewed > 0 && (
            <div className="flex items-center gap-4 text-sm text-muted-foreground">
              <span>{progress.total_reviewed} reviewed</span>
              <span>{progress.segments_created} segments</span>
            </div>
          )}
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => navigate("/")}>
              Dashboard
            </Button>
            <Button variant="outline" onClick={advanceToNext}>
              Check again
            </Button>
          </div>
        </div>
      </div>
    );
  }

  if (!episode) return null;

  return (
    <div className="flex flex-col h-screen bg-background">
      {/* Top bar */}
      <header className="flex items-center justify-between px-4 py-2 border-b border-border shrink-0">
        <div className="flex items-center gap-3">
          <span className="text-sm font-semibold tracking-tight">
            Segment Review
          </span>
          <span className="text-xs text-muted-foreground truncate max-w-[300px]">
            {episode.session_name || episode.filename}
          </span>
          {episode.duration_s > 0 && (
            <Badge variant="inline" className="text-xs tabular-nums">
              {Math.floor(episode.duration_s / 60)}:{String(Math.floor(episode.duration_s % 60)).padStart(2, "0")}
            </Badge>
          )}
        </div>

        <div className="flex items-center gap-3">
          {/* Progress stats */}
          {progress && (
            <div className="flex items-center gap-3 text-xs text-muted-foreground tabular-nums">
              {(progress.today_reviewed ?? 0) > 0 && (
                <>
                  <span className="text-emerald-500 font-medium">
                    Today: {progress.today_reviewed}
                  </span>
                  <span>{progress.today_segments ?? 0} segs</span>
                  {progress.today_avg_seconds_per_episode != null && (
                    <span>{Math.round(progress.today_avg_seconds_per_episode)}s avg</span>
                  )}
                  <span className="text-muted-foreground/40">|</span>
                </>
              )}
              <span>All: {progress.total_reviewed}</span>
              <span>{remaining} left</span>
            </div>
          )}
          <span className="text-xs text-muted-foreground">
            {user?.display_name}
          </span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate("/")}
          >
            <LogOut className="size-3.5" />
            Dashboard
          </Button>
        </div>
      </header>

      {/* Main content: video + segment editor */}
      <main className="flex-1 min-h-0 overflow-auto p-4">
        <div className="max-w-5xl mx-auto space-y-3">
          {/* Video player */}
          <div className="rounded-lg border border-border bg-black aspect-video flex items-center justify-center overflow-hidden relative">
            {hasVideo ? (
              <>
                {videoLoading && (
                  <div className="absolute inset-0 flex items-center justify-center z-10">
                    <Loader2 className="size-8 text-muted-foreground animate-spin" />
                  </div>
                )}
                <video
                  key={videoRetryKey}
                  ref={videoRef}
                  src={videoUrl}
                  crossOrigin="anonymous"
                  preload="auto"
                  className="w-full h-full object-contain"
                  autoPlay
                  muted
                  playsInline
                  onCanPlay={() => setVideoLoading(false)}
                  onError={() => {
                    setVideoLoading(false);
                    setVideoError("Video failed to load");
                  }}
                />
              </>
            ) : (
              <div className="flex flex-col items-center gap-2 text-sm text-muted-foreground">
                <XCircle className="size-6 text-destructive" />
                <span>{videoError || "No video available"}</span>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleSkip}
                >
                  Skip
                </Button>
              </div>
            )}
          </div>

          {/* Segment editor */}
          {hasVideo && (
            <SegmentEditor
              videoRef={videoRef}
              filmstripRef={filmstripRef}
              videoUrl={videoUrl}
              episodeId={episode.id}
              duration={episode.duration_s}
              datasetApproved={true}
              onExtract={handleSave}
              extractPending={saveMutation.isPending}
            />
          )}
        </div>
      </main>

      {/* Bottom action bar */}
      <footer className="flex items-center justify-between px-4 py-3 border-t border-border shrink-0">
        <div className="flex items-center gap-2">
          {/* Reject */}
          <Dialog open={rejectOpen} onOpenChange={setRejectOpen}>
            <DialogTrigger asChild>
              <Button
                variant="destructive"
                size="sm"
                disabled={rejectMutation.isPending}
              >
                {rejectMutation.isPending ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <XCircle className="size-4" />
                )}
                Reject
              </Button>
            </DialogTrigger>
            <DialogContent className="sm:max-w-sm">
              <DialogHeader>
                <DialogTitle>Reject episode</DialogTitle>
                <DialogDescription>
                  Mark this episode as rejected and move to the next one.
                </DialogDescription>
              </DialogHeader>
              <Textarea
                placeholder="Reason (optional)"
                value={rejectNotes}
                onChange={(e) => setRejectNotes(e.target.value)}
                rows={2}
                autoFocus
              />
              <DialogFooter>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setRejectOpen(false)}
                >
                  Cancel
                </Button>
                <Button
                  size="sm"
                  variant="destructive"
                  onClick={handleReject}
                  disabled={rejectMutation.isPending}
                >
                  {rejectMutation.isPending ? (
                    <Loader2 className="size-4 animate-spin" />
                  ) : (
                    "Reject"
                  )}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>

          {/* Skip */}
          <Button variant="ghost" size="sm" onClick={handleSkip}>
            <SkipForward className="size-4" />
            Skip
          </Button>
        </div>

        <div className="flex items-center gap-3">
          {/* Keyboard hints */}
          <div className="hidden sm:flex items-center gap-3 text-xs text-muted-foreground">
            <span>
              <kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">
                I
              </kbd>{" "}
              In
            </span>
            <span>
              <kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">
                O
              </kbd>{" "}
              Out
            </span>
            <span>
              <kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">
                Space
              </kbd>{" "}
              Play
            </span>
            <span>
              <kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">
                Esc
              </kbd>{" "}
              Exit
            </span>
          </div>

          {/* Save */}
          <Button
            variant="highlight"
            size="sm"
            onClick={handleSave}
            disabled={saveMutation.isPending || segmentCount === 0}
          >
            {saveMutation.isPending ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Save className="size-4" />
            )}
            Save & Next
            {segmentCount > 0 && (
              <Badge
                variant="inline"
                className="ml-1"
              >
                {segmentCount}
              </Badge>
            )}
          </Button>
        </div>
      </footer>
    </div>
  );
}
