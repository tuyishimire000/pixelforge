// Full-page QC review with rapid prev/next navigation and keyboard shortcuts.

import { useState, useCallback, useMemo, useEffect, useRef } from "react";
import { useParams, useSearchParams, useNavigate, Link } from "react-router-dom";
import { useAuth } from "@/providers/auth-provider";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  useQcResult,
  useQcQueue,
  useQcCollectionStats,
  useUpdateQc,
  useRecheckQc,
  useCameraVideos,
  pickPrimaryCamera,
  type CameraVideo,
} from "@/lib/api/qc";
import { apiClient } from "@/lib/api-client";
import { QcMetricsPanel, getApproveTarget, getRejectTarget } from "@/components/qc/qc-metrics";
import { MultiCameraPlayer, type MultiCameraPlayerHandle } from "@/components/qc/multi-camera-player";
import { ParquetViewer } from "@/components/portal/parquet-viewer";
import { RenameCamerasDialog } from "@/components/qc/rename-cameras-dialog";
import { ReassignEpisodeDialog } from "@/components/episodes/reassign-episode-dialog";
import { useKeyboardShortcut } from "@/hooks/use-keyboard-shortcut";
import { cn } from "@/lib/utils";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import {
  ArrowLeft,
  ArrowRightLeft,
  ChevronLeft,
  ChevronRight,
  CheckCircle,
  XCircle,
  RotateCcw,
  Pencil,
} from "lucide-react";

type QcFilter = "all" | "incomplete" | "needs_review" | "flagged" | "approved" | "rejected";

export function QcReviewPage() {
  const { user } = useAuth();

  const { qcId } = useParams<{ qcId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const collectionId = searchParams.get("collection_id") || null;
  const taskId = searchParams.get("task_id") || null;
  const filter = (searchParams.get("filter") || "incomplete") as QcFilter;
  const assignedToMe = searchParams.get("assigned_to_me") === "true";

  const { data: qcResult, isLoading: resultLoading } = useQcResult(qcId ?? null);
  const { data: qcQueue } = useQcQueue({ collection_id: collectionId, task_id: taskId, assigned_to_me: assignedToMe });
  const { data: collectionStats } = useQcCollectionStats(
    qcResult?.collection_id ?? null,
  );
  const updateQc = useUpdateQc();
  const recheckQc = useRecheckQc();
  const [notes, setNotes] = useState("");
  const [renameOpen, setRenameOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const [videoTime, setVideoTime] = useState(0);
  const playerRef = useRef<MultiCameraPlayerHandle>(null);
  const { data: cameraData } = useCameraVideos(qcId ?? null);

  useBreadcrumb(
    qcResult
      ? [
          ...(user?.role === "operator" && assignedToMe && collectionId
            ? [
                { label: "My Work", href: "/my/work" },
                {
                  label: qcResult.task_name ?? qcResult.collection_name ?? "QC Review",
                  href: `/my/assignments/qc/${collectionId}`,
                },
              ]
            : [
                {
                  label: user?.role === "operator"
                    ? (assignedToMe ? "QC Reviews" : "My Quality")
                    : "QC",
                  href: user?.role === "operator"
                    ? (assignedToMe ? "/qc/assigned" : "/qc")
                    : "/qc",
                },
                ...(qcResult.collection_name
                  ? [{ label: qcResult.collection_name }]
                  : []),
              ]),
          { label: `Episode #${qcResult.episode_index ?? "?"}` },
        ]
      : [],
  );

  // Build filtered navigation list — must match the tab the user came from
  const navList = useMemo(() => {
    const items = qcQueue ?? [];
    if (filter === "all")
      return items.filter((item) => item.status !== "pending" && item.status !== "discarded");
    if (filter === "incomplete")
      return items.filter((item) => item.status === "needs_review" || item.status === "flagged");
    return items.filter((item) => item.status === filter);
  }, [qcQueue, filter]);

  const currentIndex = navList.findIndex((item) => item.id === qcId);
  const prevId = currentIndex > 0 ? navList[currentIndex - 1]!.id : null;
  const nextId = currentIndex < navList.length - 1 ? navList[currentIndex + 1]!.id : null;

  // Build query string for navigation
  const qs = useMemo(() => {
    const params = new URLSearchParams();
    if (collectionId) params.set("collection_id", collectionId);
    if (taskId) params.set("task_id", taskId);
    if (assignedToMe) params.set("assigned_to_me", "true");
    if (filter !== "incomplete") params.set("filter", filter);
    const str = params.toString();
    return str ? `?${str}` : "";
  }, [collectionId, taskId, assignedToMe, filter]);

  function navigateTo(id: string) {
    navigate(`/qc/${id}${qs}`, { replace: true });
  }

  const goBack = useCallback(() => {
    if (taskId && user?.role !== "operator") {
      navigate(`/tasks/${taskId}?tab=qc`);
      return;
    }

    if (user?.role === "operator") {
      if (assignedToMe && collectionId) {
        // Back to the focused collection review page
        navigate(`/my/assignments/qc/${collectionId}`);
      } else if (assignedToMe) {
        navigate("/qc/assigned");
      } else {
        navigate("/qc");
      }
      return;
    }
    const backParams = new URLSearchParams();
    if (collectionId) backParams.set("collection_id", collectionId);
    if (filter !== "incomplete") backParams.set("filter", filter);
    const backQs = backParams.toString();
    const basePath = "/qc";
    navigate(`${basePath}${backQs ? `?${backQs}` : ""}`);
  }, [navigate, user?.role, assignedToMe, collectionId, taskId, filter]);

  const goPrev = useCallback(() => {
    if (prevId) navigateTo(prevId);
  }, [prevId, qs]);

  const goNext = useCallback(() => {
    if (nextId) navigateTo(nextId);
  }, [nextId, qs]);

  // Auto-advance after approve/reject
  function advanceAfterAction() {
    if (nextId) {
      navigateTo(nextId);
    } else if (prevId) {
      navigateTo(prevId);
    } else {
      goBack();
    }
  }

  // Prefetch next episode's primary camera URL + warm browser video cache
  useEffect(() => {
    if (!nextId) return;

    // Prefetch the camera-videos query (primary camera only — fast, single presign)
    queryClient.prefetchQuery({
      queryKey: ["qc-camera-videos", nextId, null],
      queryFn: () =>
        apiClient.get<{ cameras: CameraVideo[] }>(
          `/api/v1/qc/${nextId}/camera-videos`,
        ),
      staleTime: 50 * 60 * 1000,
    }).then(() => {
      // Once we have the URL, prefetch the actual video content via <link rel="prefetch">
      const cached = queryClient.getQueryData<{ cameras: CameraVideo[] }>([
        "qc-camera-videos", nextId, null,
      ]);
      if (!cached?.cameras?.length) return;

      const primary = pickPrimaryCamera(cached.cameras.map((c) => c.name));
      const primaryUrl = cached.cameras.find((c) => c.name === primary)?.url;
      if (!primaryUrl) return;

      // Avoid duplicate prefetch links
      const existing = document.querySelector(`link[data-prefetch-qc="${nextId}"]`);
      if (existing) return;

      const link = document.createElement("link");
      link.rel = "prefetch";
      link.as = "video";
      link.href = primaryUrl;
      link.dataset.prefetchQc = nextId;
      document.head.appendChild(link);
    });

    // Clean up any stale prefetch links when nextId changes
    return () => {
      const stale = document.querySelector(`link[data-prefetch-qc="${nextId}"]`);
      stale?.remove();
    };
  }, [nextId, queryClient]);

  const handleApprove = useCallback(() => {
    if (!qcResult) return;
    const target = getApproveTarget(qcResult.status);
    if (!target) return;
    updateQc.mutate(
      { id: qcResult.id, status: target, notes: notes || undefined },
      { onSuccess: () => advanceAfterAction() },
    );
  }, [qcResult, notes, updateQc, nextId, prevId]);

  const handleReject = useCallback(() => {
    if (!qcResult) return;
    const target = getRejectTarget(qcResult.status);
    if (!target) return;
    updateQc.mutate(
      { id: qcResult.id, status: target, notes: notes || undefined },
      { onSuccess: () => advanceAfterAction() },
    );
  }, [qcResult, notes, updateQc, nextId, prevId]);

  const handleUndo = useCallback(() => {
    if (!qcResult) return;
    if (qcResult.status !== "approved" && qcResult.status !== "rejected") return;
    updateQc.mutate(
      { id: qcResult.id, status: "needs_review" as const, notes: notes || undefined },
    );
  }, [qcResult, notes, updateQc]);

  // Keyboard shortcuts
  const canApprove = !!qcResult && !!getApproveTarget(qcResult.status);
  const canReject = !!qcResult && !!getRejectTarget(qcResult.status);
  const canUndo = !!qcResult && (qcResult.status === "approved" || qcResult.status === "rejected");

  useKeyboardShortcut("a", handleApprove, { enabled: canApprove && !updateQc.isPending });
  useKeyboardShortcut("r", handleReject, { enabled: canReject && !updateQc.isPending });
  useKeyboardShortcut("u", handleUndo, { enabled: canUndo && !updateQc.isPending });
  useKeyboardShortcut("ArrowLeft", goPrev, { enabled: !!prevId });
  useKeyboardShortcut("ArrowRight", goNext, { enabled: !!nextId });
  useKeyboardShortcut("Escape", goBack);

  if (resultLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-96" />
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="space-y-3">
            <div className="grid grid-cols-3 gap-3">
              {Array.from({ length: 9 }).map((_, i) => (
                <Skeleton key={i} className="h-24" />
              ))}
            </div>
          </div>
          <Skeleton className="h-[400px]" />
        </div>
      </div>
    );
  }

  if (!qcResult) {
    return (
      <div className="flex flex-col items-center justify-center h-[50vh] gap-3 text-muted-foreground">
        <span>QC result not found.</span>
        <Button variant="outline" onClick={goBack}>
          <ArrowLeft className="size-4" />
          Back to QC
        </Button>
      </div>
    );
  }

  const approveTarget = getApproveTarget(qcResult.status);
  const rejectTarget = getRejectTarget(qcResult.status);
  const positionLabel = currentIndex >= 0 ? `${currentIndex + 1}/${navList.length}` : null;

  return (
    <div className="space-y-4">
      {/* Top bar: back, episode info, nav, actions */}
      <div className="flex items-center gap-3 flex-wrap">
        <Button variant="ghost" size="sm" onClick={goBack}>
          <ArrowLeft className="size-4" />
          Back
        </Button>

        <div className="flex items-center gap-2">
          <h1 className="text-lg font-serif font-bold">
            Ep #{qcResult.episode_index ?? "?"}
          </h1>
          {qcResult.collection_name && (
            <span className="text-muted-foreground">
              —{" "}
              {qcResult.collection_id ? (
                <Link to={`/collections/${qcResult.collection_id}`} className="hover:underline hover:text-foreground">
                  {qcResult.collection_name}
                </Link>
              ) : (
                qcResult.collection_name
              )}
            </span>
          )}
          {qcResult.task_id && qcResult.task_name && (
            <span className="text-muted-foreground">
              ·{" "}
              <Link to={`/tasks/${qcResult.task_id}`} className="hover:underline hover:text-foreground">
                {qcResult.task_name}
              </Link>
            </span>
          )}
          {positionLabel && (
            <Badge variant="inline" className="bg-muted text-muted-foreground ml-1">
              {positionLabel}
            </Badge>
          )}
        </div>

        <div className="flex items-center gap-1 ml-auto">
          <Button
            variant="outline"
            size="sm"
            onClick={goPrev}
            disabled={!prevId}
          >
            <ChevronLeft className="size-4" />
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={goNext}
            disabled={!nextId}
          >
            <ChevronRight className="size-4" />
          </Button>
        </div>

        <div className="flex items-center gap-2">
          {user?.role !== "operator" && qcResult.episode_id && taskId && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setReassignOpen(true)}
            >
              <ArrowRightLeft className="size-4" />
              Reassign
            </Button>
          )}
          {["flagged", "needs_review"].includes(qcResult.status) && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => recheckQc.mutate(qcResult.id)}
              disabled={recheckQc.isPending}
            >
              <RotateCcw className={cn("size-4", recheckQc.isPending && "animate-spin")} />
              {recheckQc.isPending ? "Rechecking..." : "Recheck"}
            </Button>
          )}
          {canUndo && (
            <Button
              variant="outline"
              size="sm"
              onClick={handleUndo}
              disabled={updateQc.isPending}
            >
              <RotateCcw className="size-4" />
              Undo
              <kbd className="ml-1 px-1 py-0.5 bg-background/50 border border-border rounded text-[10px] font-mono text-muted-foreground">U</kbd>
            </Button>
          )}
          {rejectTarget && (
            <Button
              variant="destructive"
              size="sm"
              onClick={handleReject}
              disabled={updateQc.isPending}
            >
              <XCircle className="size-4" />
              Reject
              <kbd className="ml-1 px-1 py-0.5 bg-background/20 border border-white/20 rounded text-[10px] font-mono">R</kbd>
            </Button>
          )}
          {approveTarget && (
            <Button
              variant="highlight"
              size="sm"
              onClick={handleApprove}
              disabled={updateQc.isPending}
            >
              <CheckCircle className="size-4" />
              Approve
              <kbd className="ml-1 px-1 py-0.5 bg-background/20 border border-white/20 rounded text-[10px] font-mono">A</kbd>
            </Button>
          )}
        </div>
      </div>

      {/* Main content: tabs left, video right */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Left: Stats / Data tabs */}
        <Tabs defaultValue="stats" className="min-w-0">
          <TabsList>
            <TabsTrigger value="stats">Stats</TabsTrigger>
            <TabsTrigger value="data">Data</TabsTrigger>
          </TabsList>

          <TabsContent value="stats">
            <QcMetricsPanel
              qcResult={qcResult}
              collectionStats={collectionStats}
              notes={notes || qcResult.notes || ""}
              onNotesChange={setNotes}
            />
          </TabsContent>

          <TabsContent value="data">
            {qcResult.episode_id ? (
              <ParquetViewer
                episodeId={qcResult.episode_id}
                currentVideoTime={videoTime}
                onSeekToTime={(t) => playerRef.current?.seekToTime(t)}
              />
            ) : (
              <p className="text-sm text-muted-foreground py-8 text-center">
                No episode data available
              </p>
            )}
          </TabsContent>
        </Tabs>

        {/* Right: Video */}
        <div className="flex flex-col">
          <div className="flex items-center gap-2 mb-2">
            <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
              Camera Videos
            </label>
            {user?.role !== "operator" && (
              <Button
                variant="ghost"
                size="sm"
                className="h-5 px-1.5 text-muted-foreground hover:text-foreground"
                onClick={() => setRenameOpen(true)}
              >
                <Pencil className="size-3" />
              </Button>
            )}
          </div>
          <div className="flex-1 min-h-[200px] rounded-lg border border-border bg-surface/50 p-3 flex flex-col">
            <MultiCameraPlayer
              ref={playerRef}
              qcId={qcResult.id}
              onTimeUpdate={setVideoTime}
            />
          </div>
        </div>
      </div>

      {/* Keyboard shortcut hint */}
      <div className="flex items-center justify-center gap-4 text-xs text-muted-foreground border-t border-border pt-3 flex-wrap">
        {canApprove && <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">A</kbd> Approve</span>}
        {canReject && <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">R</kbd> Reject</span>}
        {canUndo && <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">U</kbd> Undo</span>}
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">&larr;</kbd> Prev</span>
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">&rarr;</kbd> Next</span>
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">Esc</kbd> Back</span>
        <span className="text-muted-foreground/60">·</span>
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">Space</kbd> Play</span>
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">,</kbd><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono ml-0.5">.</kbd> Frame</span>
        <span><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono">[</kbd><kbd className="px-1.5 py-0.5 bg-muted rounded text-[10px] font-mono ml-0.5">]</kbd> Speed</span>
      </div>

      {qcResult.episode_id && cameraData?.cameras && (
        <RenameCamerasDialog
          open={renameOpen}
          onOpenChange={setRenameOpen}
          cameraNames={cameraData.cameras.map((c) => c.name)}
          episodeId={qcResult.episode_id}
          qcId={qcResult.id}
        />
      )}

      {qcResult.episode_id && taskId && (
        <ReassignEpisodeDialog
          open={reassignOpen}
          onOpenChange={setReassignOpen}
          episodeId={qcResult.episode_id}
          currentTaskId={taskId}
          onSuccess={goNext}
        />
      )}
    </div>
  );
}
