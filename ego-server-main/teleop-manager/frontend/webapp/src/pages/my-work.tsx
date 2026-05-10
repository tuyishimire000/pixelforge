// Unified operator work page: recording assignments, QC reviews, and annotations.

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Calendar,
  ChevronDown,
  ChevronRight,
  Inbox,
  ShieldCheck,
  Video,
} from "lucide-react";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useMyAssignments,
  useMyQcAssignmentsDashboard,
  useStartAssignment,
  type MyAssignment,
  type MyQcAssignmentSummary,
} from "@/lib/api/me";
import {
  useMyAnnotationQueue,
  useUpdateAssignment,
} from "@/lib/api/annotation-assignments";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { toast } from "sonner";
import type { AnnotatorQueueGroup, AnnotatorQueueItem } from "@/lib/types";

// ---- Section Header ----

function SectionHeader({
  icon: Icon,
  label,
  badge,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  badge?: number;
}) {
  return (
    <div className="flex items-center gap-2 pt-2">
      <div className="h-px flex-1 bg-border" />
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
        <Icon className="size-3.5" />
        {label}
        {badge != null && badge > 0 && (
          <Badge variant="pill" className="ml-1 bg-highlight/10 text-highlight text-[9px] px-2 py-0">
            {badge}
          </Badge>
        )}
      </div>
      <div className="h-px flex-1 bg-border" />
    </div>
  );
}

// ---- Recording Assignment Card ----

function RecordingCard({ assignment }: { assignment: MyAssignment }) {
  const navigate = useNavigate();
  const [expanded, setExpanded] = useState(false);
  const startAssignment = useStartAssignment();
  const pct = assignment.target_episodes > 0
    ? Math.min(100, Math.round((assignment.completed_episodes / assignment.target_episodes) * 100))
    : 0;

  return (
    <Card>
      <CardHeader
        className="cursor-pointer select-none"
        onClick={() => setExpanded((p) => !p)}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-start gap-2">
            {expanded ? <ChevronDown className="size-4 mt-1 shrink-0" /> : <ChevronRight className="size-4 mt-1 shrink-0" />}
            <div>
              <CardTitle className="text-base">
                {assignment.task.name}
                {assignment.name && (
                  <span className="font-normal text-muted-foreground"> — {assignment.name}</span>
                )}
              </CardTitle>
              {assignment.task.description && (
                <p className="text-[12px] text-muted-foreground mt-0.5 line-clamp-1">
                  {assignment.task.description}
                </p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {assignment.due_date && (
              <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
                <Calendar className="size-3" />
                {new Date(assignment.due_date).toLocaleDateString()}
              </span>
            )}
            <Badge variant="pill">{assignment.status}</Badge>
            {assignment.status === "assigned" && (
              <Button
                variant="highlight"
                size="sm"
                disabled={startAssignment.isPending}
                onClick={(e) => {
                  e.stopPropagation();
                  startAssignment.mutate(assignment.id, {
                    onSuccess: () => toast.success("Collection started"),
                    onError: () => toast.error("Failed to start"),
                  });
                }}
              >
                Start
              </Button>
            )}
          </div>
        </div>

        <div className="flex items-center gap-3 mt-3">
          <Progress value={pct} className="flex-1 h-2" />
          <span className="text-[11px] text-muted-foreground w-28 text-right">
            {assignment.completed_episodes}/{assignment.target_episodes} ({pct}%)
          </span>
        </div>
      </CardHeader>

      {expanded && (
        <CardContent>
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate(`/my/assignments/${assignment.id}`)}
          >
            View details →
          </Button>
        </CardContent>
      )}
    </Card>
  );
}

// ---- QC Review Card ----

function QcReviewCard({ summary }: { summary: MyQcAssignmentSummary }) {
  const navigate = useNavigate();
  const pct = summary.total_assigned > 0
    ? Math.round((summary.reviewed_count / summary.total_assigned) * 100)
    : 0;

  return (
    <Card
      className="cursor-pointer hover:border-highlight/30 transition-colors"
      onClick={() => navigate(`/my/assignments/qc/${summary.collection_id}`)}
    >
      <CardHeader>
        <div className="flex items-start justify-between gap-2">
          <CardTitle className="text-base">{summary.task_name}</CardTitle>
          <div className="flex items-center gap-2 shrink-0">
            {summary.pending_count > 0 ? (
              <Badge variant="pill" className="bg-orange-500/10 text-orange-600 dark:text-orange-400">
                {summary.pending_count} pending
              </Badge>
            ) : (
              <Badge variant="pill" className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                Done
              </Badge>
            )}
          </div>
        </div>
        <div className="flex items-center gap-3 mt-2">
          <Progress value={pct} className="flex-1 h-2" />
          <span className="text-[11px] text-muted-foreground w-28 text-right">
            {summary.reviewed_count}/{summary.total_assigned} reviewed
          </span>
        </div>
      </CardHeader>
    </Card>
  );
}

// ---- Annotation Queue Card ----

function AnnotationCard({
  group,
  onItemClick,
}: {
  group: AnnotatorQueueGroup;
  onItemClick: (item: AnnotatorQueueItem) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const active = group.items.filter((i) => i.status !== "verified").length;
  const inProgress = group.items.filter((i) => i.status === "in_progress").length;
  const pct = group.total > 0 ? Math.round((group.done / group.total) * 100) : 0;

  return (
    <Card>
      <CardHeader
        className="cursor-pointer select-none"
        onClick={() => setExpanded((p) => !p)}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-start gap-2">
            {expanded ? <ChevronDown className="size-4 mt-1 shrink-0" /> : <ChevronRight className="size-4 mt-1 shrink-0" />}
            <div>
              <CardTitle className="text-base">{group.task_name}</CardTitle>
              <p className="text-[12px] text-muted-foreground mt-0.5">
                {active} active{inProgress > 0 && `, ${inProgress} in progress`}
              </p>
            </div>
          </div>
          <Badge variant="pill">{group.done}/{group.total} done</Badge>
        </div>
        <div className="flex items-center gap-3 mt-2">
          <Progress value={pct} className="flex-1 h-2" />
          <span className="text-[11px] text-muted-foreground w-16 text-right">{pct}%</span>
        </div>
      </CardHeader>

      {expanded && (
        <CardContent>
          <div className="space-y-1.5">
            {group.items.map((item) => (
              <div
                key={item.id}
                className="flex items-center justify-between py-1.5 px-2 rounded-md hover:bg-muted/50 cursor-pointer"
                onClick={() => onItemClick(item)}
              >
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[12px]">#{item.episode_index}</span>
                  <span className="text-[12px] text-muted-foreground">{item.collection_name}</span>
                </div>
                <Badge variant="inline" className="text-[9px]">{item.status.replace("_", " ")}</Badge>
              </div>
            ))}
          </div>
        </CardContent>
      )}
    </Card>
  );
}

// ---- Main Page ----

export function MyWorkPage() {
  const navigate = useNavigate();
  const { data: recordings, isLoading: recLoading } = useMyAssignments();
  const { data: qcSummaries, isLoading: qcLoading } = useMyQcAssignmentsDashboard();
  const { data: annotationGroups, isLoading: annLoading } = useMyAnnotationQueue();
  const updateAssignment = useUpdateAssignment();

  useBreadcrumb([{ label: "My Work" }]);

  const isLoading = recLoading || qcLoading || annLoading;

  const qcPending = (qcSummaries ?? []).reduce((sum, s) => sum + s.pending_count, 0);
  const annActive = (annotationGroups ?? []).reduce(
    (sum, g) => sum + g.items.filter((i) => i.status !== "verified").length, 0,
  );

  const hasRecordings = (recordings?.length ?? 0) > 0;
  const hasQc = (qcSummaries?.length ?? 0) > 0;
  const hasAnnotations = (annotationGroups?.length ?? 0) > 0;
  const hasAnything = hasRecordings || hasQc || hasAnnotations;

  function handleAnnotationClick(item: AnnotatorQueueItem) {
    if (item.status === "assigned" || item.status === "rejected") {
      updateAssignment.mutate({ id: item.id, status: "in_progress" });
    }
    navigate(
      `/annotations/editor/${item.episode_id}?taskId=${item.task_id}&assignmentId=${item.id}&from=my-work`,
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-serif text-[28px]">My Work</h1>
        <p className="text-[13px] text-muted-foreground mt-1.5">
          Recording, QC review, and annotation assignments
        </p>
      </div>

      {isLoading ? (
        <div className="space-y-4">
          {[1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}
        </div>
      ) : !hasAnything ? (
        <Card>
          <CardContent className="py-10 text-center">
            <Inbox className="size-8 text-muted-foreground/30 mx-auto mb-2" />
            <p className="text-muted-foreground text-[14px]">No assignments yet.</p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {/* QC Reviews first (most urgent) */}
          {hasQc && (
            <>
              <SectionHeader icon={ShieldCheck} label="QC Reviews" badge={qcPending} />
              {qcSummaries!.map((s) => (
                <QcReviewCard key={s.collection_id} summary={s} />
              ))}
            </>
          )}

          {/* Annotations */}
          {hasAnnotations && (
            <>
              <SectionHeader icon={Inbox} label="Annotations" badge={annActive} />
              {annotationGroups!.map((g) => (
                <AnnotationCard
                  key={g.task_id}
                  group={g}
                  onItemClick={handleAnnotationClick}
                />
              ))}
            </>
          )}

          {/* Recordings */}
          {hasRecordings && (
            <>
              <SectionHeader icon={Video} label="Data Collection" />
              {recordings!.map((a) => (
                <RecordingCard key={a.id} assignment={a} />
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}
