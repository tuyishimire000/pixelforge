// /ego/review — pipeline control panel + review queue entry point.
// If episodes are ready for review, redirects to the first one.
// Otherwise shows live pipeline progress with pod launch controls.

import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Loader2,
  ClipboardCheck,
  RefreshCw,
  CheckCircle2,
  Clock,
  Wrench,
  Eye,
  ChevronRight,
  Zap,
  Play,
  Square,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  useReviewQueue,
  useEgoStats,
  useEgoPipelineStatus,
  useLaunchPods,
  useListPods,
  useStopPods,
} from "@/lib/api/ego";
import { toast } from "sonner";

function StageRow({
  icon,
  color,
  label,
  count,
  total,
  detail,
  actionLabel,
  actionIcon,
  onAction,
  isPending,
}: {
  icon: React.ReactNode;
  color: string;
  label: string;
  count: number;
  total?: number;
  detail?: string;
  actionLabel?: string;
  actionIcon?: React.ReactNode;
  onAction?: () => void;
  isPending?: boolean;
}) {
  const pct = total && total > 0 ? Math.round(((total - count) / total) * 100) : count === 0 ? 100 : 0;

  return (
    <div className="flex items-center gap-4 rounded-lg border border-border bg-card p-4">
      <div className={`flex items-center justify-center w-10 h-10 rounded-lg ${color} shrink-0`}>
        {icon}
      </div>
      <div className="flex-1 min-w-0 space-y-1.5">
        <div className="flex items-center justify-between">
          <span className="text-sm font-medium">{label}</span>
          <span className="text-sm tabular-nums font-semibold">{count.toLocaleString()}</span>
        </div>
        {total !== undefined && total > 0 && (
          <div className="h-1.5 bg-muted rounded-full overflow-hidden">
            <div
              className="h-full bg-emerald-500 rounded-full transition-all duration-700"
              style={{ width: `${pct}%` }}
            />
          </div>
        )}
        {detail && (
          <p className="text-xs text-muted-foreground">{detail}</p>
        )}
      </div>
      {actionLabel && onAction && (
        <Button
          size="sm"
          variant="outline"
          className="shrink-0 text-xs"
          onClick={onAction}
          disabled={isPending}
        >
          {isPending ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            actionIcon
          )}
          {actionLabel}
        </Button>
      )}
    </div>
  );
}

export function EgoReviewRedirect() {
  const navigate = useNavigate();
  const [podCount, setPodCount] = useState(2);
  const [workersPerPod, setWorkersPerPod] = useState(6);

  const { data, isLoading, refetch, isRefetching } = useReviewQueue();
  const { data: stats } = useEgoStats();
  const { data: pipeline } = useEgoPipelineStatus();
  const { data: podsData } = useListPods();
  const launchPods = useLaunchPods();
  const stopPods = useStopPods();

  const hasItems = data && data.items.length > 0;
  const activePods = podsData?.pods ?? [];
  const extractPods = activePods.filter(p => p.component === "extract").length;
  const cropPods = activePods.filter(p => p.component === "crop").length;
  const hamerPods = activePods.filter(p => p.component === "hamer").length;

  // Derived counts
  const proxyPending = stats?.proxy_status_counts?.pending ?? 0;
  const proxyGenerating = stats?.proxy_status_counts?.generating ?? 0;
  const proxyReady = stats?.proxy_status_counts?.ready ?? 0;
  const totalEpisodes = stats?.total_episodes ?? 0;
  const totalAwaitingProxy = proxyPending + proxyGenerating;

  const totalSegments = pipeline
    ? Object.values(pipeline.segment_stages).reduce((a, b) => a + b, 0)
    : 0;
  const segmentsWithHamer = pipeline?.segment_outputs.has_hamer ?? 0;
  const segmentsNeedHamer = Math.max(0, totalSegments - segmentsWithHamer);
  const segmentsWithOverlay = pipeline?.segment_outputs.has_overlay ?? 0;

  const reviewTotal = data?.total ?? 0;

  // Auto-redirect if queue has items
  useEffect(() => {
    if (isLoading) return;
    if (hasItems) {
      navigate(`/ego/episodes/${data.items[0]!.id}?queue=1`, { replace: true });
    }
  }, [data, isLoading, navigate, hasItems]);

  if (isLoading || hasItems) {
    return (
      <div className="flex items-center justify-center h-[50vh]">
        <Loader2 className="size-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const allClear = totalAwaitingProxy === 0 && reviewTotal === 0 && segmentsNeedHamer === 0;

  const handleLaunch = (component: string) => {
    const workers = component === "hamer" ? 1 : workersPerPod;
    const pods = component === "hamer" ? 1 : podCount;
    launchPods.mutate(
      { component, pods, workers },
      {
        onSuccess: (r) =>
          toast.success(`Launched ${r.launched} ${component} pod${r.launched !== 1 ? "s" : ""}`),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  const handleStop = (component?: string) => {
    stopPods.mutate(
      { component },
      {
        onSuccess: (r) =>
          toast.success(`Terminated ${r.terminated} pod${r.terminated !== 1 ? "s" : ""}`),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  return (
    <div className="max-w-2xl mx-auto py-8 px-4 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-semibold">Pipeline Control</h2>
          <p className="text-sm text-muted-foreground mt-1">
            {activePods.length > 0
              ? `${activePods.length} pod${activePods.length !== 1 ? "s" : ""} running`
              : allClear
                ? "All stages complete."
                : "Launch pods to process pipeline stages"}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5">
            <label className="text-xs text-muted-foreground whitespace-nowrap">Pods</label>
            <Input
              type="number"
              min={1}
              max={20}
              value={podCount}
              onChange={(e) => setPodCount(Math.max(1, Math.min(20, Number(e.target.value) || 2)))}
              className="w-14 h-8 text-xs tabular-nums"
            />
          </div>
          <div className="flex items-center gap-1.5">
            <label className="text-xs text-muted-foreground whitespace-nowrap">Workers</label>
            <Input
              type="number"
              min={1}
              max={16}
              value={workersPerPod}
              onChange={(e) => setWorkersPerPod(Math.max(1, Math.min(16, Number(e.target.value) || 6)))}
              className="w-14 h-8 text-xs tabular-nums"
            />
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => refetch()}
            disabled={isRefetching}
          >
            {isRefetching ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <RefreshCw className="size-3.5" />
            )}
          </Button>
        </div>
      </div>

      {/* Overall progress */}
      {totalEpisodes > 0 && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">Overall</span>
            <span className="tabular-nums text-muted-foreground">
              {proxyReady} / {totalEpisodes} proxied
            </span>
          </div>
          <div className="h-2 bg-muted rounded-full overflow-hidden">
            <div
              className="h-full bg-emerald-500 rounded-full transition-all duration-700"
              style={{ width: `${totalEpisodes > 0 ? Math.round((proxyReady / totalEpisodes) * 100) : 0}%` }}
            />
          </div>
        </div>
      )}

      {/* Pipeline stages */}
      <div className="space-y-3">
        {/* 1. Extract (proxy gen) */}
        <StageRow
          icon={<Clock className="size-5 text-amber-500" />}
          color="bg-amber-500/10"
          label="Extract (Proxy Gen)"
          count={totalAwaitingProxy}
          total={totalEpisodes}
          detail={
            extractPods > 0
              ? `${extractPods} pod${extractPods !== 1 ? "s" : ""} running — ${proxyPending} pending, ${proxyGenerating} generating`
              : totalAwaitingProxy > 0
                ? `${proxyPending} pending, ${proxyGenerating} generating`
                : "All episodes have proxy videos"
          }
          actionLabel={totalAwaitingProxy > 0 ? "Launch" : undefined}
          actionIcon={<Zap className="size-3.5" />}
          onAction={totalAwaitingProxy > 0 ? () => handleLaunch("extract") : undefined}
          isPending={launchPods.isPending}
        />

        <div className="flex justify-center">
          <ChevronRight className="size-4 text-muted-foreground/30 rotate-90" />
        </div>

        {/* 2. Segment Review (manual) */}
        <StageRow
          icon={<Eye className="size-5 text-blue-500" />}
          color="bg-blue-500/10"
          label="Segment Review"
          count={reviewTotal}
          detail={
            reviewTotal > 0
              ? "Episodes ready — review and mark segments"
              : "No episodes awaiting review"
          }
          actionLabel={reviewTotal > 0 ? "Review" : undefined}
          actionIcon={<ClipboardCheck className="size-3.5" />}
          onAction={
            reviewTotal > 0
              ? () => navigate(`/ego/episodes/${data!.items[0]!.id}?queue=1`)
              : undefined
          }
        />

        <div className="flex justify-center">
          <ChevronRight className="size-4 text-muted-foreground/30 rotate-90" />
        </div>

        {/* 3. Crop */}
        <StageRow
          icon={<Play className="size-5 text-orange-500" />}
          color="bg-orange-500/10"
          label="Crop Segments"
          count={0}
          detail={
            cropPods > 0
              ? `${cropPods} crop pod${cropPods !== 1 ? "s" : ""} running (auto-launches HaMeR after)`
              : "Crop reviewed episodes into segments"
          }
          actionLabel="Launch"
          actionIcon={<Zap className="size-3.5" />}
          onAction={() => handleLaunch("crop")}
          isPending={launchPods.isPending}
        />

        <div className="flex justify-center">
          <ChevronRight className="size-4 text-muted-foreground/30 rotate-90" />
        </div>

        {/* 4. HaMeR */}
        <StageRow
          icon={<Wrench className="size-5 text-purple-500" />}
          color="bg-purple-500/10"
          label="HaMeR Hand Tracking"
          count={segmentsNeedHamer}
          total={totalSegments}
          detail={
            hamerPods > 0
              ? `${hamerPods} GPU pod${hamerPods !== 1 ? "s" : ""} running — ${segmentsWithHamer} / ${totalSegments} tracked`
              : totalSegments > 0
                ? `${segmentsWithHamer} / ${totalSegments} segments tracked`
                : "No segments extracted yet"
          }
          actionLabel={segmentsNeedHamer > 0 ? "Launch" : undefined}
          actionIcon={<Zap className="size-3.5" />}
          onAction={segmentsNeedHamer > 0 ? () => handleLaunch("hamer") : undefined}
          isPending={launchPods.isPending}
        />

        <div className="flex justify-center">
          <ChevronRight className="size-4 text-muted-foreground/30 rotate-90" />
        </div>

        {/* 5. Complete */}
        <StageRow
          icon={<CheckCircle2 className="size-5 text-emerald-500" />}
          color="bg-emerald-500/10"
          label="Complete"
          count={segmentsWithOverlay}
          detail={`${segmentsWithOverlay} segments with overlay video`}
        />
      </div>

      {/* Running pods + stop button */}
      {activePods.length > 0 && (
        <div className="flex items-center justify-between rounded-lg border border-border bg-muted/30 px-4 py-3">
          <div className="text-sm">
            <span className="font-medium">{activePods.length} active pod{activePods.length !== 1 ? "s" : ""}</span>
            <span className="text-muted-foreground ml-2">
              ({activePods.map(p => p.component).filter((v, i, a) => a.indexOf(v) === i).join(", ")})
            </span>
          </div>
          <Button
            size="sm"
            variant="destructive"
            onClick={() => handleStop()}
            disabled={stopPods.isPending}
          >
            {stopPods.isPending ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Square className="size-3.5" />
            )}
            Stop All
          </Button>
        </div>
      )}

      {/* All clear */}
      {allClear && activePods.length === 0 && (
        <div className="flex flex-col items-center gap-3 py-6 text-center">
          <div className="flex items-center justify-center w-12 h-12 rounded-full bg-emerald-500/10">
            <CheckCircle2 className="size-6 text-emerald-500" />
          </div>
          <p className="text-sm text-muted-foreground">All pipeline stages complete. Nice work!</p>
        </div>
      )}
    </div>
  );
}
