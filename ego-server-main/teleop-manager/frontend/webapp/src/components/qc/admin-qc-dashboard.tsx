import { useState, useMemo, useCallback } from "react";
import { Link } from "react-router-dom";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  SegmentedControl,
  SegmentedControlItem,
} from "@/components/ui/segmented-control";
import {
  useQcTaskSummary,
  useUpdateTaskPriority,
  type QcTaskSummary,
} from "@/lib/api/qc";
import {
  useEgoStats,
  useReviewerStats,
  useEgoDatasets,
  useUpdateEgoDatasetPriority,
} from "@/lib/api/ego";
import {
  useAnnotatorStats,
  useReviewQueue,
} from "@/lib/api/annotation-assignments";
import {
  DndContext,
  closestCenter,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import {
  ShieldCheck,
  Clock,
  AlertTriangle,
  CheckCircle2,
  Play,
  GripVertical,
  Eye,
  FileCheck,
  ArrowRight,
} from "lucide-react";

// ---- KPI Card ----

function KpiCard({
  icon: Icon,
  iconColor,
  label,
  value,
  isLoading,
}: {
  icon: React.ComponentType<{ className?: string }>;
  iconColor: string;
  label: string;
  value: string | number;
  isLoading?: boolean;
}) {
  if (isLoading) {
    return (
      <Card>
        <CardContent className="pt-6">
          <Skeleton className="h-8 w-20" />
          <Skeleton className="h-4 w-24 mt-2" />
        </CardContent>
      </Card>
    );
  }
  return (
    <Card>
      <CardContent className="pt-6">
        <div className="flex items-center gap-2">
          <Icon className={`size-4 ${iconColor}`} />
          <span className="text-2xl font-bold">{value}</span>
        </div>
        <p className="text-sm text-muted-foreground mt-1">{label}</p>
      </CardContent>
    </Card>
  );
}

// ---- Status Bar ----

function StatusBar({ task }: { task: QcTaskSummary }) {
  const total = task.total_episodes - task.pending_count;
  if (total <= 0) return null;

  const segments = [
    { count: task.approved_count, color: "bg-emerald-500", label: "Approved" },
    { count: task.rejected_count, color: "bg-red-500", label: "Rejected" },
    { count: task.flagged_count, color: "bg-orange-500", label: "Flagged" },
    {
      count: task.needs_review_count,
      color: "bg-blue-500",
      label: "Needs Review",
    },
  ];

  return (
    <div className="flex h-2 w-full overflow-hidden rounded-full bg-muted">
      {segments.map(
        (seg) =>
          seg.count > 0 && (
            <div
              key={seg.label}
              className={`${seg.color} transition-all`}
              style={{ width: `${(seg.count / total) * 100}%` }}
              title={`${seg.label}: ${seg.count}`}
            />
          ),
      )}
    </div>
  );
}

// ---- Sortable Row ----

function SortableRow({
  id,
  children,
}: {
  id: string;
  children: React.ReactNode;
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id });

  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
  };

  return (
    <tr
      ref={setNodeRef}
      style={style}
      className={`border-b last:border-b-0 ${isDragging ? "opacity-50 bg-muted" : ""}`}
    >
      <td className="w-8 px-2 py-3 cursor-grab" {...attributes} {...listeners}>
        <GripVertical className="size-4 text-muted-foreground" />
      </td>
      {children}
    </tr>
  );
}

// ---- Teleop Tab ----

function TeleopTab() {
  const { data: tasks, isLoading } = useQcTaskSummary();
  const priorityMutation = useUpdateTaskPriority();

  const sorted = useMemo(() => {
    if (!tasks) return [];
    return [...tasks].sort((a, b) => {
      if (b.needs_attention !== a.needs_attention)
        return b.needs_attention - a.needs_attention;
      return b.total_episodes - a.total_episodes;
    });
  }, [tasks]);

  const [order, setOrder] = useState<string[] | null>(null);
  const orderedTasks = useMemo(() => {
    if (!order) return sorted;
    const map = new Map(sorted.map((t) => [t.task_id, t]));
    return order.map((id) => map.get(id)).filter(Boolean) as QcTaskSummary[];
  }, [sorted, order]);

  const totals = useMemo(() => {
    if (!tasks || tasks.length === 0) return null;
    const needsReview = tasks.reduce((s, t) => s + t.needs_review_count, 0);
    const flagged = tasks.reduce((s, t) => s + t.flagged_count, 0);
    const humanReviewed = tasks.reduce((s, t) => s + t.human_reviewed, 0);
    const approved = tasks.reduce((s, t) => s + t.approved_count, 0);
    const totalEpisodes = tasks.reduce((s, t) => s + t.total_episodes, 0);
    const passRate = humanReviewed > 0 ? approved / humanReviewed : null;
    return { needsReview, flagged, passRate, totalEpisodes };
  }, [tasks]);

  const sensors = useSensors(
    useSensor(PointerSensor),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );

  const handleDragEnd = useCallback(
    (event: DragEndEvent) => {
      const { active, over } = event;
      if (!over || active.id === over.id) return;

      const currentIds = orderedTasks.map((t) => t.task_id);
      const oldIndex = currentIds.indexOf(active.id as string);
      const newIndex = currentIds.indexOf(over.id as string);
      const newOrder = arrayMove(currentIds, oldIndex, newIndex);
      setOrder(newOrder);
      priorityMutation.mutate({ task_ids: newOrder });
    },
    [orderedTasks, priorityMutation],
  );

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <KpiCard
          icon={Clock}
          iconColor="text-blue-500"
          label="Needs Review"
          value={totals?.needsReview ?? 0}
          isLoading={isLoading}
        />
        <KpiCard
          icon={AlertTriangle}
          iconColor="text-orange-500"
          label="Flagged"
          value={totals?.flagged ?? 0}
          isLoading={isLoading}
        />
        <KpiCard
          icon={CheckCircle2}
          iconColor="text-emerald-500"
          label="Pass Rate"
          value={
            totals?.passRate !== null && totals?.passRate !== undefined
              ? `${Math.round(totals.passRate * 100)}%`
              : "—"
          }
          isLoading={isLoading}
        />
        <KpiCard
          icon={ShieldCheck}
          iconColor="text-blue-500"
          label="Total Episodes"
          value={totals?.totalEpisodes ?? 0}
          isLoading={isLoading}
        />
      </div>

      {isLoading ? (
        <Card>
          <CardContent className="pt-6 space-y-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </CardContent>
        </Card>
      ) : orderedTasks.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-16 text-center">
            <ShieldCheck className="size-12 text-muted-foreground/40 mb-4" />
            <h3 className="text-lg font-medium">No QC results yet</h3>
            <p className="text-sm text-muted-foreground mt-1">
              QC results will appear here once episodes are analyzed.
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <DndContext
              sensors={sensors}
              collisionDetection={closestCenter}
              onDragEnd={handleDragEnd}
            >
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-muted-foreground">
                    <th className="w-8 px-2 py-3" />
                    <th className="px-3 py-3 font-medium">Task</th>
                    <th className="px-3 py-3 font-medium w-48">Status</th>
                    <th className="px-3 py-3 font-medium text-right">
                      Episodes
                    </th>
                    <th className="px-3 py-3 font-medium text-right">
                      Pass Rate
                    </th>
                    <th className="px-3 py-3 font-medium text-right">
                      Attention
                    </th>
                    <th className="w-10" />
                  </tr>
                </thead>
                <tbody>
                  <SortableContext
                    items={orderedTasks.map((t) => t.task_id)}
                    strategy={verticalListSortingStrategy}
                  >
                    {orderedTasks.map((task) => (
                      <SortableRow key={task.task_id} id={task.task_id}>
                        <td className="px-3 py-3">
                          <div className="font-medium truncate max-w-[200px]">
                            {task.task_name}
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          <StatusBar task={task} />
                        </td>
                        <td className="px-3 py-3 text-right tabular-nums">
                          {task.total_episodes}
                        </td>
                        <td className="px-3 py-3 text-right tabular-nums">
                          {task.pass_rate !== null
                            ? `${Math.round(task.pass_rate * 100)}%`
                            : "—"}
                        </td>
                        <td className="px-3 py-3 text-right">
                          {task.needs_attention > 0 && (
                            <Badge
                              variant="pill"
                              className="bg-red-500/10 text-red-500"
                            >
                              {task.needs_attention}
                            </Badge>
                          )}
                        </td>
                        <td className="px-3 py-3">
                          <Button variant="ghost" size="icon" asChild>
                            <Link to={`/tasks/${task.task_id}?tab=qc`}>
                              <ArrowRight className="size-4" />
                            </Link>
                          </Button>
                        </td>
                      </SortableRow>
                    ))}
                  </SortableContext>
                </tbody>
              </table>
            </DndContext>
          </div>
        </Card>
      )}
    </div>
  );
}

// ---- Ego Tab ----

function EgoTab() {
  const { data: stats, isLoading: statsLoading } = useEgoStats();
  const { data: reviewerData, isLoading: reviewersLoading } =
    useReviewerStats();
  const { data: datasets, isLoading: datasetsLoading } = useEgoDatasets();
  const priorityMutation = useUpdateEgoDatasetPriority();

  const isLoading = statsLoading || datasetsLoading;

  // Derive QC counts from stats
  const qcCounts = useMemo(() => {
    const ep = stats?.episode_status_counts ?? {};
    const pending = ep["uploaded"] ?? 0;
    const processed = ep["processed"] ?? 0;
    return {
      pendingReview: pending,
      processed,
      totalEpisodes: stats?.total_episodes ?? 0,
      totalHours: stats?.total_hours ?? 0,
    };
  }, [stats]);

  // Per-dataset list for drag-to-reorder
  const [order, setOrder] = useState<string[] | null>(null);
  const orderedDatasets = useMemo(() => {
    if (!datasets) return [];
    const active = datasets.filter((d) => d.status === "active" || d.status === "approved");
    if (!order) return active;
    const map = new Map(active.map((d) => [d.id, d]));
    return order
      .map((id) => map.get(id))
      .filter(Boolean) as typeof active;
  }, [datasets, order]);

  const sensors = useSensors(
    useSensor(PointerSensor),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );

  const handleDragEnd = useCallback(
    (event: DragEndEvent) => {
      const { active, over } = event;
      if (!over || active.id === over.id) return;

      const currentIds = orderedDatasets.map((d) => d.id);
      const oldIndex = currentIds.indexOf(active.id as string);
      const newIndex = currentIds.indexOf(over.id as string);
      const newOrder = arrayMove(currentIds, oldIndex, newIndex);
      setOrder(newOrder);
      priorityMutation.mutate({ dataset_ids: newOrder });
    },
    [orderedDatasets, priorityMutation],
  );

  const todayReviewed = useMemo(() => {
    if (!reviewerData?.reviewers) return 0;
    return reviewerData.reviewers.reduce((s, r) => s + r.today_total, 0);
  }, [reviewerData]);

  const totalSegments = useMemo(() => {
    if (!reviewerData?.reviewers) return 0;
    return reviewerData.reviewers.reduce((s, r) => s + r.segments_created, 0);
  }, [reviewerData]);

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <KpiCard
          icon={Clock}
          iconColor="text-blue-500"
          label="Pending Review"
          value={qcCounts.pendingReview}
          isLoading={isLoading}
        />
        <KpiCard
          icon={CheckCircle2}
          iconColor="text-emerald-500"
          label="Reviewed Today"
          value={todayReviewed}
          isLoading={reviewersLoading}
        />
        <KpiCard
          icon={Eye}
          iconColor="text-purple-500"
          label="Total Segments"
          value={totalSegments}
          isLoading={reviewersLoading}
        />
        <KpiCard
          icon={ShieldCheck}
          iconColor="text-blue-500"
          label="Total Episodes"
          value={qcCounts.totalEpisodes}
          isLoading={isLoading}
        />
      </div>

      {isLoading ? (
        <Card>
          <CardContent className="pt-6 space-y-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </CardContent>
        </Card>
      ) : orderedDatasets.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-16 text-center">
            <Eye className="size-12 text-muted-foreground/40 mb-4" />
            <h3 className="text-lg font-medium">No ego datasets yet</h3>
            <p className="text-sm text-muted-foreground mt-1">
              Ego datasets will appear here once recordings are uploaded.
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <DndContext
              sensors={sensors}
              collisionDetection={closestCenter}
              onDragEnd={handleDragEnd}
            >
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-muted-foreground">
                    <th className="w-8 px-2 py-3" />
                    <th className="px-3 py-3 font-medium">Dataset</th>
                    <th className="px-3 py-3 font-medium text-right">
                      Episodes
                    </th>
                    <th className="px-3 py-3 font-medium text-right">
                      Duration
                    </th>
                    <th className="px-3 py-3 font-medium text-right">
                      Status
                    </th>
                    <th className="w-10" />
                  </tr>
                </thead>
                <tbody>
                  <SortableContext
                    items={orderedDatasets.map((d) => d.id)}
                    strategy={verticalListSortingStrategy}
                  >
                    {orderedDatasets.map((ds) => (
                      <SortableRow key={ds.id} id={ds.id}>
                        <td className="px-3 py-3">
                          <div className="font-medium truncate max-w-[200px]">
                            {ds.name}
                          </div>
                        </td>
                        <td className="px-3 py-3 text-right tabular-nums">
                          {ds.episode_count}
                        </td>
                        <td className="px-3 py-3 text-right tabular-nums">
                          {ds.total_duration_s > 0
                            ? `${(ds.total_duration_s / 3600).toFixed(1)}h`
                            : "—"}
                        </td>
                        <td className="px-3 py-3 text-right">
                          <Badge variant="outline">{ds.status}</Badge>
                        </td>
                        <td className="px-3 py-3">
                          <Button variant="ghost" size="icon" asChild>
                            <Link to={`/ego/${ds.id}`}>
                              <ArrowRight className="size-4" />
                            </Link>
                          </Button>
                        </td>
                      </SortableRow>
                    ))}
                  </SortableContext>
                </tbody>
              </table>
            </DndContext>
          </div>
        </Card>
      )}
    </div>
  );
}

// ---- Annotations Tab ----

function AnnotationsTab() {
  const { data: annotatorData, isLoading: annotatorLoading } =
    useAnnotatorStats();
  const { data: reviewQueue, isLoading: queueLoading } = useReviewQueue();

  const isLoading = annotatorLoading || queueLoading;

  const totals = useMemo(() => {
    const awaitingReview = reviewQueue?.length ?? 0;
    const totalCompleted =
      annotatorData?.reduce((s, a) => s + a.completion_count, 0) ?? 0;
    const totalRejected =
      annotatorData?.reduce((s, a) => s + a.rejection_count, 0) ?? 0;
    const rejectionRate =
      totalCompleted + totalRejected > 0
        ? totalRejected / (totalCompleted + totalRejected)
        : null;
    const avgTurnaround = annotatorData?.length
      ? annotatorData.reduce(
          (s, a) => s + (a.average_turnaround_hours ?? 0),
          0,
        ) / annotatorData.filter((a) => a.average_turnaround_hours !== null).length || null
      : null;
    return { awaitingReview, totalCompleted, rejectionRate, avgTurnaround };
  }, [annotatorData, reviewQueue]);

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <KpiCard
          icon={Clock}
          iconColor="text-blue-500"
          label="Awaiting Review"
          value={totals.awaitingReview}
          isLoading={isLoading}
        />
        <KpiCard
          icon={CheckCircle2}
          iconColor="text-emerald-500"
          label="Verified Total"
          value={totals.totalCompleted}
          isLoading={isLoading}
        />
        <KpiCard
          icon={AlertTriangle}
          iconColor="text-orange-500"
          label="Rejection Rate"
          value={
            totals.rejectionRate !== null
              ? `${Math.round(totals.rejectionRate * 100)}%`
              : "—"
          }
          isLoading={isLoading}
        />
        <KpiCard
          icon={FileCheck}
          iconColor="text-blue-500"
          label="Avg Turnaround"
          value={
            totals.avgTurnaround !== null
              ? `${totals.avgTurnaround.toFixed(1)}h`
              : "—"
          }
          isLoading={isLoading}
        />
      </div>

      {isLoading ? (
        <Card>
          <CardContent className="pt-6 space-y-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </CardContent>
        </Card>
      ) : !annotatorData || annotatorData.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-16 text-center">
            <FileCheck className="size-12 text-muted-foreground/40 mb-4" />
            <h3 className="text-lg font-medium">No annotation data yet</h3>
            <p className="text-sm text-muted-foreground mt-1">
              Annotator stats will appear here once annotations are distributed.
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-muted-foreground">
                  <th className="px-3 py-3 font-medium">Annotator</th>
                  <th className="px-3 py-3 font-medium text-right">
                    Completed
                  </th>
                  <th className="px-3 py-3 font-medium text-right">
                    Rejected
                  </th>
                  <th className="px-3 py-3 font-medium text-right">
                    In Progress
                  </th>
                  <th className="px-3 py-3 font-medium text-right">
                    Avg Turnaround
                  </th>
                </tr>
              </thead>
              <tbody>
                {annotatorData.map((a) => (
                  <tr key={a.annotator_id} className="border-b last:border-b-0">
                    <td className="px-3 py-3">
                      <div className="font-medium">
                        {a.display_name || a.email}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      {a.completion_count}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      {a.rejection_count > 0 ? (
                        <span className="text-red-500">
                          {a.rejection_count}
                        </span>
                      ) : (
                        0
                      )}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      {a.in_progress_count}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      {a.average_turnaround_hours !== null
                        ? `${a.average_turnaround_hours.toFixed(1)}h`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}

// ---- Tab config ----

type TabId = "teleop" | "ego" | "annotations";

const TAB_CONFIG: Record<
  TabId,
  { label: string; reviewPath: string; reviewLabel: string }
> = {
  teleop: {
    label: "Teleop",
    reviewPath: "/qc/review",
    reviewLabel: "Start Reviewing",
  },
  ego: {
    label: "Ego",
    reviewPath: "/ego/segment",
    reviewLabel: "Start Reviewing",
  },
  annotations: {
    label: "Annotations",
    reviewPath: "/annotations/review",
    reviewLabel: "Review Submissions",
  },
};

// ---- Main component ----

export function AdminQcDashboard() {
  const [activeTab, setActiveTab] = useState<TabId>("teleop");
  const config = TAB_CONFIG[activeTab];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-serif font-bold">QC Dashboard</h1>
          <p className="text-muted-foreground mt-1">
            Quality control overview across all pipelines.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <SegmentedControl
            value={activeTab}
            onValueChange={(v) => setActiveTab(v as TabId)}
          >
            <SegmentedControlItem value="teleop">Teleop</SegmentedControlItem>
            <SegmentedControlItem value="ego">Ego</SegmentedControlItem>
            <SegmentedControlItem value="annotations">
              Annotations
            </SegmentedControlItem>
          </SegmentedControl>
          <Button asChild>
            <Link to={config.reviewPath}>
              <Play className="size-4" />
              {config.reviewLabel}
            </Link>
          </Button>
        </div>
      </div>

      {activeTab === "teleop" && <TeleopTab />}
      {activeTab === "ego" && <EgoTab />}
      {activeTab === "annotations" && <AnnotationsTab />}
    </div>
  );
}
