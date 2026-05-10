// Ego data overview: pipeline funnel, datasets table, and all-episodes listing.

import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  createColumnHelper,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  flexRender,
} from "@tanstack/react-table";
import { useQueryClient } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useEgoDatasets,
  useEgoStats,
  useDiscoverR2,
  useReviewQueue,
  useEgoPipelineStatus,
  useLaunchPods,
  useListPods,
  useStopPods,
  useReviewerStats,
  useRequeueSegments,
  egoKeys,
} from "@/lib/api/ego";
import { apiClient } from "@/lib/api-client";
import type { EgoDataset, PaginatedEgoEpisodes } from "@/lib/types";
import {
  Eye,
  ClipboardCheck,
  Loader2,
  FolderSync,
  Clock,
  Wrench,
  CheckCircle2,
  ChevronRight,
  Zap,
  Play,
  Film,
  RotateCcw,
  Rocket,
} from "lucide-react";
import { EgoAllEpisodesTab } from "@/components/ego/ego-all-episodes-tab";
import { toast } from "sonner";
import type { ReviewerStat } from "@/lib/api/ego";

// ---- Helpers ----

function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function formatBytes(bytes: number): string {
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}

const statusVariant: Record<string, "default" | "secondary" | "outline"> = {
  active: "default",
  approved: "default",
  processing: "secondary",
  archived: "outline",
};

// ---- Reviewer stats tab ----

function ReviewerStatsTab() {
  const { data, isLoading } = useReviewerStats();

  if (isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <Skeleton key={i} className="h-12 w-full" />
        ))}
      </div>
    );
  }

  const reviewers = data?.reviewers ?? [];

  if (reviewers.length === 0) {
    return (
      <div className="text-center text-muted-foreground py-12 text-sm">
        No reviews yet.
      </div>
    );
  }

  // Sort by total reviewed (descending)
  const sorted = [...reviewers].sort((a, b) => b.total - a.total);

  return (
    <div className="rounded-md border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Reviewer</TableHead>
            <TableHead className="text-right">Passed</TableHead>
            <TableHead className="text-right">Rejected</TableHead>
            <TableHead className="text-right">Total</TableHead>
            <TableHead className="text-right">Segments</TableHead>
            <TableHead className="text-right">Last Review</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {sorted.map((r: ReviewerStat) => (
            <TableRow key={r.reviewer_id}>
              <TableCell>
                <div>
                  <span className="font-medium text-sm">{r.display_name}</span>
                  <span className="text-xs text-muted-foreground ml-2">{r.email}</span>
                </div>
              </TableCell>
              <TableCell className="text-right tabular-nums text-emerald-600">{r.passed}</TableCell>
              <TableCell className="text-right tabular-nums text-red-500">{r.rejected}</TableCell>
              <TableCell className="text-right tabular-nums font-medium">{r.total}</TableCell>
              <TableCell className="text-right tabular-nums">{r.segments_created}</TableCell>
              <TableCell className="text-right text-xs text-muted-foreground">
                {r.last_review ? new Date(r.last_review).toLocaleDateString() : "—"}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {data?.remaining !== undefined && (
        <div className="px-4 py-2 border-t text-xs text-muted-foreground">
          {data.remaining} episodes remaining in review queue
        </div>
      )}
    </div>
  );
}

// ---- Column definitions ----

const col = createColumnHelper<EgoDataset>();

const columns = [
  col.accessor("name", {
    header: "Dataset",
    cell: (info) => (
      <span className="font-medium text-foreground">{info.getValue()}</span>
    ),
  }),
  col.accessor("episode_count", {
    header: "Episodes",
    cell: (info) => info.getValue().toLocaleString(),
  }),
  col.accessor("total_duration_s", {
    header: "Duration",
    cell: (info) => formatDuration(info.getValue()),
  }),
  col.accessor("total_size_bytes", {
    header: "Size",
    cell: (info) => formatBytes(info.getValue()),
  }),
  col.accessor("status", {
    header: "Status",
    cell: (info) => (
      <Badge variant={statusVariant[info.getValue()] ?? "outline"}>
        {info.getValue()}
      </Badge>
    ),
  }),
  col.accessor("device_id", {
    header: "Device",
    cell: (info) => (
      <span className="text-muted-foreground text-sm">
        {info.getValue() ?? "-"}
      </span>
    ),
  }),
  col.accessor("created_at", {
    header: "Created",
    cell: (info) =>
      new Date(info.getValue()).toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
      }),
  }),
];

// ---- Pipeline Funnel ----

interface StageCardProps {
  label: string;
  count: number;
  icon: React.ReactNode;
  color: string;
  action?: React.ReactNode;
  onClick?: () => void;
}

function StageCard({ label, count, icon, color, action, onClick }: StageCardProps) {
  return (
    <Card
      className={`flex-1 min-w-[140px] transition-colors ${onClick ? "cursor-pointer hover:bg-muted/50" : ""}`}
      onClick={onClick}
    >
      <CardContent className="pt-4 pb-3 px-4 space-y-2">
        <div className="flex items-center gap-2">
          <span className={color}>{icon}</span>
          <span className="text-xs font-medium text-muted-foreground">{label}</span>
        </div>
        <div className="text-2xl font-bold tabular-nums">{count.toLocaleString()}</div>
        {action && <div onClick={(e) => e.stopPropagation()}>{action}</div>}
      </CardContent>
    </Card>
  );
}

// Recommended defaults per component
const COMPONENT_DEFAULTS: Record<string, { pods: number; workers: number; gpu: boolean; description: string }> = {
  extract: { pods: 2, workers: 6, gpu: false, description: "Convert .egorec files to proxy MP4 videos" },
  crop: { pods: 2, workers: 6, gpu: false, description: "Extract reviewed segments from episodes" },
  hamer: { pods: 1, workers: 1, gpu: true, description: "Hand pose estimation (GPU required)" },
  rrd: { pods: 2, workers: 2, gpu: false, description: "Build overlay videos and Rerun recordings" },
};

function LaunchDialog({
  component,
  open,
  onOpenChange,
  launchPods,
}: {
  component: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  launchPods: ReturnType<typeof useLaunchPods>;
}) {
  const defaults = component ? COMPONENT_DEFAULTS[component] : null;
  const [pods, setPods] = useState(defaults?.pods ?? 2);
  const [workers, setWorkers] = useState(defaults?.workers ?? 2);

  // Reset to defaults when component changes
  useEffect(() => {
    if (defaults) {
      setPods(defaults.pods);
      setWorkers(defaults.workers);
    }
  }, [component]);

  const handleLaunch = () => {
    if (!component) return;
    launchPods.mutate(
      { component, pods, workers },
      {
        onSuccess: (data) => {
          const parts = [`Launched ${data.launched} ${component} pod${data.launched !== 1 ? "s" : ""}`];
          if (data.requeued) parts.push(`(${data.requeued} segments queued for processing)`);
          toast.success(parts.join(" "));
          onOpenChange(false);
        },
        onError: (err) => toast.error(err.message),
      },
    );
  };

  if (!component || !defaults) return null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[400px]">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Rocket className="size-4" />
            Launch {component.charAt(0).toUpperCase() + component.slice(1)} Pods
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-4 py-2">
          <p className="text-sm text-muted-foreground">{defaults.description}</p>
          {defaults.gpu && (
            <p className="text-xs text-amber-500">GPU pods run in EU-RO-1 with 1 worker per pod.</p>
          )}
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label htmlFor="pod-count">Pods</Label>
              <Input
                id="pod-count"
                type="number"
                min={1}
                max={defaults.gpu ? 4 : 20}
                value={pods}
                onChange={(e) => setPods(Math.max(1, Math.min(defaults.gpu ? 4 : 20, Number(e.target.value) || 1)))}
                className="tabular-nums"
              />
              <p className="text-xs text-muted-foreground">Recommended: {defaults.pods}</p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="worker-count">Workers per pod</Label>
              <Input
                id="worker-count"
                type="number"
                min={1}
                max={defaults.gpu ? 1 : 12}
                value={workers}
                onChange={(e) => setWorkers(Math.max(1, Math.min(defaults.gpu ? 1 : 12, Number(e.target.value) || 1)))}
                className="tabular-nums"
                disabled={defaults.gpu}
              />
              <p className="text-xs text-muted-foreground">Recommended: {defaults.workers}</p>
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button onClick={handleLaunch} disabled={launchPods.isPending}>
            {launchPods.isPending ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Rocket className="size-4" />
            )}
            Launch {pods} pod{pods !== 1 ? "s" : ""}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function PipelineFunnel({
  stats,
  reviewTotal,
  pipeline,
  onStartReview,
  reviewLoading,
  launchPods,
  activePodCount,
  requeue,
}: {
  stats: { total_episodes: number; total_datasets: number; total_hours: number; total_size_bytes: number; proxy_status_counts: Record<string, number>; episode_status_counts?: Record<string, number> };
  reviewTotal: number;
  pipeline: { segment_stages: Record<string, number>; segment_outputs: { has_hamer: number; has_rrd: number; has_overlay: number }; requeue_counts?: { hamer: number; rrd: number } } | undefined;
  onStartReview: () => void;
  reviewLoading: boolean;
  launchPods: ReturnType<typeof useLaunchPods>;
  activePodCount: number;
  requeue: ReturnType<typeof useRequeueSegments>;
}) {
  const [launchComponent, setLaunchComponent] = useState<string | null>(null);

  const proxyPending = (stats.proxy_status_counts.pending ?? 0) + (stats.proxy_status_counts.generating ?? 0);

  // Segment-level counts from pipeline status
  const totalSegments = pipeline ? Object.values(pipeline.segment_stages).reduce((a, b) => a + b, 0) : 0;
  const segmentsWithHamer = pipeline?.segment_outputs.has_hamer ?? 0;
  const segmentsWithOverlay = pipeline?.segment_outputs.has_overlay ?? 0;
  const segmentsNeedHamer = Math.max(0, totalSegments - segmentsWithHamer);
  const segmentsNeedRrd = Math.max(0, segmentsWithHamer - segmentsWithOverlay);

  // Progress: episodes that have been reviewed (have segments) as % of total
  const totalEps = stats.total_episodes || 1;
  const reviewed = totalEps - reviewTotal - proxyPending;
  const progressPct = Math.round(Math.max(0, reviewed / totalEps) * 100);

  const requeueHamer = pipeline?.requeue_counts?.hamer ?? 0;
  const requeueRrd = pipeline?.requeue_counts?.rrd ?? 0;

  const navigate = useNavigate();

  const handleRequeue = (stage: "hamer" | "rrd") => {
    requeue.mutate(
      { stage },
      {
        onSuccess: (data) =>
          toast.success(`Re-queued ${data.requeued} segment${data.requeued !== 1 ? "s" : ""} for ${stage.toUpperCase()}`),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  const openLaunchDialog = useCallback((component: string) => setLaunchComponent(component), []);

  return (
    <div className="space-y-4">
      <LaunchDialog
        component={launchComponent}
        open={launchComponent !== null}
        onOpenChange={(open) => { if (!open) setLaunchComponent(null); }}
        launchPods={launchPods}
      />

      {/* Progress bar */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-sm">
          <span className="text-muted-foreground font-medium">Pipeline</span>
          <span className="tabular-nums text-muted-foreground">{progressPct}% reviewed</span>
        </div>
        <div className="h-2 bg-muted rounded-full overflow-hidden">
          <div
            className="h-full bg-emerald-500 rounded-full transition-all duration-500"
            style={{ width: `${progressPct}%` }}
          />
        </div>
      </div>

      {/* Stage cards */}
      <div className="flex gap-3 flex-wrap">
        <StageCard
          label="Awaiting Proxy"
          count={proxyPending}
          icon={<Clock className="size-4" />}
          color="text-amber-500"
          onClick={proxyPending > 0 ? () => navigate("/ego?tab=episodes") : undefined}
          action={
            proxyPending > 0 ? (
              <Button
                size="sm"
                variant="outline"
                className="w-full text-xs h-7"
                onClick={() => openLaunchDialog("extract")}
              >
                <Zap className="size-3" />
                Launch Extract
              </Button>
            ) : undefined
          }
        />

        <div className="flex items-center text-muted-foreground/30">
          <ChevronRight className="size-4" />
        </div>

        <StageCard
          label="Ready for Review"
          count={reviewTotal}
          icon={<Eye className="size-4" />}
          color="text-blue-500"
          onClick={reviewTotal > 0 ? () => onStartReview() : undefined}
          action={
            reviewTotal > 0 ? (
              <Button
                size="sm"
                variant="highlight"
                className="w-full text-xs h-7"
                onClick={onStartReview}
                disabled={reviewLoading}
              >
                {reviewLoading ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <ClipboardCheck className="size-3" />
                )}
                Start Review
              </Button>
            ) : undefined
          }
        />

        <div className="flex items-center text-muted-foreground/30">
          <ChevronRight className="size-4" />
        </div>

        <StageCard
          label="Need HaMeR"
          count={segmentsNeedHamer}
          icon={<Wrench className="size-4" />}
          color="text-purple-500"
          action={
            segmentsNeedHamer > 0 || requeueHamer > 0 ? (
              <div className="flex gap-1.5 w-full">
                <Button
                  size="sm"
                  variant="outline"
                  className="flex-1 text-xs h-7"
                  onClick={() => openLaunchDialog("hamer")}
                >
                  <Play className="size-3" />
                  Launch
                </Button>
                {requeueHamer > 0 && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="text-xs h-7 text-amber-500 hover:text-amber-400"
                    onClick={() => handleRequeue("hamer")}
                    disabled={requeue.isPending}
                    title={`Re-queue ${requeueHamer} failed/stuck segment${requeueHamer !== 1 ? "s" : ""}`}
                  >
                    {requeue.isPending ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <RotateCcw className="size-3" />
                    )}
                    {requeueHamer}
                  </Button>
                )}
              </div>
            ) : undefined
          }
        />

        <div className="flex items-center text-muted-foreground/30">
          <ChevronRight className="size-4" />
        </div>

        <StageCard
          label="Need RRD"
          count={segmentsNeedRrd}
          icon={<Film className="size-4" />}
          color="text-orange-500"
          action={
            segmentsNeedRrd > 0 || requeueRrd > 0 ? (
              <div className="flex gap-1.5 w-full">
                <Button
                  size="sm"
                  variant="outline"
                  className="flex-1 text-xs h-7"
                  onClick={() => openLaunchDialog("rrd")}
                >
                  <Play className="size-3" />
                  Launch
                </Button>
                {requeueRrd > 0 && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="text-xs h-7 text-amber-500 hover:text-amber-400"
                    onClick={() => handleRequeue("rrd")}
                    disabled={requeue.isPending}
                    title={`Re-queue ${requeueRrd} failed/stuck segment${requeueRrd !== 1 ? "s" : ""}`}
                  >
                    {requeue.isPending ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <RotateCcw className="size-3" />
                    )}
                    {requeueRrd}
                  </Button>
                )}
              </div>
            ) : undefined
          }
        />

        <div className="flex items-center text-muted-foreground/30">
          <ChevronRight className="size-4" />
        </div>

        <StageCard
          label="Complete"
          count={segmentsWithOverlay}
          icon={<CheckCircle2 className="size-4" />}
          color="text-emerald-500"
        />

        {activePodCount > 0 && (
          <>
            <div className="flex items-center text-muted-foreground/30">
              <ChevronRight className="size-4" />
            </div>
            <StageCard
              label="Active Pods"
              count={activePodCount}
              icon={<Play className="size-4" />}
              color="text-blue-500"
            />
          </>
        )}
      </div>

      {/* Compact summary */}
      <div className="flex items-center text-xs text-muted-foreground gap-4">
        <span>{stats.total_datasets} datasets</span>
        <span className="text-muted-foreground/30">|</span>
        <span>{stats.total_episodes.toLocaleString()} episodes</span>
        <span className="text-muted-foreground/30">|</span>
        <span>{stats.total_hours.toFixed(1)}h recorded</span>
        <span className="text-muted-foreground/30">|</span>
        <span>{formatBytes(stats.total_size_bytes)}</span>
      </div>
    </div>
  );
}

// ---- Page ----

export function EgoDatasetsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const currentTab = searchParams.get("tab") === "episodes" ? "episodes" : "datasets";
  const [reviewLoading, setReviewLoading] = useState(false);

  const { data: datasets, isLoading } = useEgoDatasets();
  const { data: stats } = useEgoStats();
  const { data: reviewQueue } = useReviewQueue();
  const { data: pipeline } = useEgoPipelineStatus();
  const discoverR2 = useDiscoverR2();
  const launchPods = useLaunchPods();
  const requeue = useRequeueSegments();
  const { data: podsData } = useListPods();

  const table = useReactTable({
    data: datasets ?? [],
    columns,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    initialState: { sorting: [{ id: "created_at", desc: true }] },
  });

  const handleTabChange = (value: string) => {
    setSearchParams(value === "datasets" ? {} : { tab: value }, { replace: true });
  };

  const handleStartReview = async () => {
    setReviewLoading(true);
    try {
      const data = await queryClient.fetchQuery({
        queryKey: egoKeys.reviewQueue(),
        queryFn: () => apiClient.get<PaginatedEgoEpisodes>("/api/v1/ego/review/queue"),
      });
      if (data.items.length > 0) {
        navigate(`/ego/episodes/${data.items[0]!.id}?queue=1`);
      } else {
        toast.info("No episodes need review right now");
      }
    } catch {
      toast.error("Failed to load review queue");
    } finally {
      setReviewLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-serif font-bold">Ego Data</h1>
        <Button
          variant="outline"
          size="sm"
          onClick={() =>
            discoverR2.mutate(undefined, {
              onSuccess: (data) => {
                if (data.new_episodes === 0) {
                  toast.info("No new files found in R2");
                } else {
                  toast.success(
                    `Discovered ${data.new_episodes} new episode${data.new_episodes !== 1 ? "s" : ""} across ${data.datasets.length} dataset${data.datasets.length !== 1 ? "s" : ""}`,
                  );
                }
              },
              onError: (err) => toast.error(err.message),
            })
          }
          disabled={discoverR2.isPending}
        >
          {discoverR2.isPending ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <FolderSync className="size-4" />
          )}
          Sync from R2
        </Button>
      </div>

      {/* Pipeline funnel */}
      {stats ? (
        <PipelineFunnel
          stats={stats}
          reviewTotal={reviewQueue?.total ?? 0}
          pipeline={pipeline}
          onStartReview={handleStartReview}
          reviewLoading={reviewLoading}
          launchPods={launchPods}
          activePodCount={podsData?.pods?.length ?? 0}
          requeue={requeue}
        />
      ) : (
        <Skeleton className="h-[180px] w-full" />
      )}

      <Tabs value={currentTab} onValueChange={handleTabChange}>
        <TabsList>
          <TabsTrigger value="datasets">Datasets</TabsTrigger>
          <TabsTrigger value="episodes">All Episodes</TabsTrigger>
          <TabsTrigger value="reviewers">Reviewers</TabsTrigger>
        </TabsList>

        <TabsContent value="datasets">
          {isLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : (
            <div className="rounded-md border">
              <Table>
                <TableHeader>
                  {table.getHeaderGroups().map((headerGroup) => (
                    <TableRow key={headerGroup.id}>
                      {headerGroup.headers.map((header) => (
                        <TableHead key={header.id}>
                          {flexRender(header.column.columnDef.header, header.getContext())}
                        </TableHead>
                      ))}
                    </TableRow>
                  ))}
                </TableHeader>
                <TableBody>
                  {table.getRowModel().rows.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={columns.length} className="text-center text-muted-foreground py-8">
                        No ego datasets yet.
                      </TableCell>
                    </TableRow>
                  ) : (
                    table.getRowModel().rows.map((row) => (
                      <TableRow
                        key={row.id}
                        className="cursor-pointer hover:bg-muted/50 transition-colors"
                        onClick={() => navigate(`/ego/${row.original.id}`)}
                      >
                        {row.getVisibleCells().map((cell) => (
                          <TableCell key={cell.id}>
                            {flexRender(cell.column.columnDef.cell, cell.getContext())}
                          </TableCell>
                        ))}
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </div>
          )}
        </TabsContent>

        <TabsContent value="episodes">
          <EgoAllEpisodesTab />
        </TabsContent>

        <TabsContent value="reviewers">
          <ReviewerStatsTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}
