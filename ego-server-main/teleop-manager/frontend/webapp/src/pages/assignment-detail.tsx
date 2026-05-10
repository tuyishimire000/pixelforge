import { useState } from "react";
import { useParams, Link } from "react-router-dom";
import { ArrowLeft, ChevronDown, ChevronRight } from "lucide-react";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { useMyAssignments, useMyEpisodes, useStartAssignment, usePauseAssignment, useResumeAssignment, type MyEpisode } from "@/lib/api/me";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { QcFeedback } from "@/components/operator/qc-feedback";

function EpisodeRow({ ep }: { ep: MyEpisode }) {
  const [expanded, setExpanded] = useState(false);
  const qcStatus = ep.qc?.status;
  const qcLabel = !qcStatus
    ? "—"
    : qcStatus === "approved"
      ? "✓ approved"
      : qcStatus === "needs_review"
        ? "🔍 needs review"
        : qcStatus === "rejected"
          ? "✗ rejected"
          : qcStatus === "flagged"
            ? "🚩 flagged"
            : "⏳ " + qcStatus;
  const qcClass = !qcStatus
    ? "text-muted-foreground"
    : qcStatus === "approved"
      ? "bg-green-100 text-green-800"
      : qcStatus === "needs_review"
        ? "bg-blue-100 text-blue-800"
        : qcStatus === "rejected"
          ? "bg-red-100 text-red-800"
          : qcStatus === "flagged"
            ? "bg-orange-100 text-orange-800"
            : "bg-gray-100 text-gray-600";

  return (
    <>
      <tr className="border-b last:border-0">
        <td className="py-2 pr-4 font-mono">{ep.episode_index}</td>
        <td className="py-2 pr-4">
          <Badge variant="inline">{ep.status}</Badge>
        </td>
        <td className="py-2 pr-4">
          {ep.duration_secs != null ? `${ep.duration_secs.toFixed(1)}s` : "—"}
        </td>
        <td className="py-2 pr-4">
          <button
            onClick={() => ep.qc && setExpanded((p) => !p)}
            className={`inline-flex items-center gap-1 ${ep.qc ? "cursor-pointer hover:underline" : ""}`}
            disabled={!ep.qc}
          >
            <Badge variant="inline" className={qcClass}>{qcLabel}</Badge>
            {ep.qc && (expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />)}
          </button>
        </td>
        <td className="py-2 text-muted-foreground">
          {ep.created_at ? new Date(ep.created_at).toLocaleString() : "—"}
        </td>
      </tr>
      {expanded && ep.qc && (
        <tr>
          <td colSpan={5} className="px-4 pb-3">
            <QcFeedback qc={ep.qc} />
          </td>
        </tr>
      )}
    </>
  );
}

export function AssignmentDetailPage() {
  const { collectionId } = useParams<{ collectionId: string }>();
  const { data: assignments, isLoading: assignLoading } = useMyAssignments();
  const { data: episodes, isLoading: epsLoading } = useMyEpisodes(collectionId);
  const startAssignment = useStartAssignment();
  const pauseAssignment = usePauseAssignment();
  const resumeAssignment = useResumeAssignment();

  const assignment = assignments?.find((a) => a.id === collectionId);

  useBreadcrumb(
    assignment
      ? [{ label: "My Assignments", href: "/my/assignments" }, { label: assignment.task.name }]
      : [],
  );

  if (assignLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (!assignment) {
    return (
      <div className="space-y-4">
        <Link to="/my/assignments" className="text-sm text-muted-foreground hover:underline flex items-center gap-1">
          <ArrowLeft className="h-4 w-4" /> Back to assignments
        </Link>
        <p className="text-muted-foreground">Assignment not found.</p>
      </div>
    );
  }

  const rawPct = assignment.target_episodes > 0
    ? Math.round((assignment.completed_episodes / assignment.target_episodes) * 100)
    : 0;
  const pct = Math.min(100, rawPct);
  const overTarget = rawPct > 100;

  const completedEps = episodes?.filter((e) => e.status === "completed") ?? [];
  const avgDuration = completedEps.length > 0
    ? completedEps.reduce((s, e) => s + (e.duration_secs ?? 0), 0) / completedEps.length
    : 0;
  const humanReviewedEps = completedEps.filter((e) => e.qc?.status === "approved" || e.qc?.status === "rejected");
  const qcPassed = humanReviewedEps.filter((e) => e.qc?.status === "approved").length;
  const qcPassRate = humanReviewedEps.length > 0 ? Math.round((qcPassed / humanReviewedEps.length) * 100) : 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <Link to="/my/assignments" className="text-sm text-muted-foreground hover:underline flex items-center gap-1 mb-2">
          <ArrowLeft className="h-4 w-4" /> Back to assignments
        </Link>
        <h1 className="text-2xl font-serif font-bold">{assignment.task.name}</h1>
        <div className="flex items-center gap-2 mt-1">
          {assignment.name && <span className="text-muted-foreground">{assignment.name}</span>}
          <Badge variant="pill">{assignment.status}</Badge>
          {assignment.status === "assigned" && (
            <Button
              variant="highlight"
              size="sm"
              disabled={startAssignment.isPending}
              onClick={() =>
                startAssignment.mutate(assignment.id, {
                  onSuccess: () => toast.success("Collection started"),
                  onError: () => toast.error("Failed to start"),
                })
              }
            >
              {startAssignment.isPending ? "Starting…" : "Start Collection"}
            </Button>
          )}
          {assignment.status === "in_progress" && (
            <Button
              variant="outline"
              size="sm"
              disabled={pauseAssignment.isPending}
              onClick={() =>
                pauseAssignment.mutate(assignment.id, {
                  onSuccess: () => toast.success("Collection paused"),
                  onError: () => toast.error("Failed to pause"),
                })
              }
            >
              {pauseAssignment.isPending ? "Pausing…" : "Pause"}
            </Button>
          )}
          {assignment.status === "paused" && (
            <Button
              variant="highlight"
              size="sm"
              disabled={resumeAssignment.isPending}
              onClick={() =>
                resumeAssignment.mutate(assignment.id, {
                  onSuccess: () => toast.success("Collection resumed"),
                  onError: () => toast.error("Failed to resume"),
                })
              }
            >
              {resumeAssignment.isPending ? "Resuming…" : "Resume"}
            </Button>
          )}
          {assignment.status === "completed" && (
            <Badge variant="pill" className="bg-green-100 text-green-800">Completed ✓</Badge>
          )}
        </div>
        <div className="flex items-center gap-3 mt-3">
          <Progress value={pct} className="flex-1 h-3" />
          <span className="text-sm text-muted-foreground font-medium">
            {assignment.completed_episodes}/{assignment.target_episodes} ({rawPct}%)
          </span>
        </div>
      </div>

      {/* Stats row */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card><CardContent className="pt-0">
          <p className="text-sm text-muted-foreground">Completed</p>
          <p className="text-2xl font-serif font-bold">{assignment.completed_episodes}<span className="text-base font-normal text-muted-foreground">/{assignment.target_episodes}</span></p>
        </CardContent></Card>
        <Card><CardContent className="pt-0">
          <p className="text-sm text-muted-foreground">Discarded</p>
          <p className="text-2xl font-serif font-bold">{assignment.discarded_episodes}</p>
        </CardContent></Card>
        <Card><CardContent className="pt-0">
          <p className="text-sm text-muted-foreground">Avg Duration</p>
          <p className="text-2xl font-serif font-bold">{avgDuration.toFixed(1)}<span className="text-base font-normal text-muted-foreground">s</span></p>
        </CardContent></Card>
        <Card><CardContent className="pt-0">
          <p className="text-sm text-muted-foreground">QC Pass Rate</p>
          <p className={`text-2xl font-serif font-bold ${qcPassRate >= 90 ? "text-green-600" : qcPassRate >= 70 ? "text-yellow-600" : "text-red-600"}`}>{qcPassRate}%</p>
        </CardContent></Card>
      </div>

      {/* Task info */}
      <Card>
        <CardHeader><CardTitle>Task Details</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          {assignment.task.description && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">Description</p>
              <p className="text-sm">{assignment.task.description}</p>
            </div>
          )}
          {assignment.task.setup_notes && (
            <div className="bg-highlight-soft border border-highlight/20 rounded-lg p-3">
              <p className="text-xs font-medium text-highlight mb-1">Setup Notes</p>
              <p className="text-sm whitespace-pre-wrap">{assignment.task.setup_notes}</p>
            </div>
          )}
          {assignment.task.objects_list && assignment.task.objects_list.length > 0 && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">Objects</p>
              <div className="flex flex-wrap gap-1.5">
                {assignment.task.objects_list.map((obj) => (
                  <Badge key={obj} variant="inline" className="text-xs">{obj}</Badge>
                ))}
              </div>
            </div>
          )}
          {assignment.task.expected_action_sequence && assignment.task.expected_action_sequence.length > 0 && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">Expected Steps</p>
              <ol className="list-decimal list-inside space-y-0.5 text-sm">
                {assignment.task.expected_action_sequence.map((step, i) => (
                  <li key={i}>{step}</li>
                ))}
              </ol>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Episodes table */}
      <Card>
        <CardHeader><CardTitle>Episodes</CardTitle></CardHeader>
        <CardContent>
          {epsLoading ? (
            <Skeleton className="h-40 w-full" />
          ) : !episodes?.length ? (
            <p className="text-sm text-muted-foreground">No episodes recorded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-muted-foreground">
                    <th className="py-2 pr-4">#</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 pr-4">Duration</th>
                    <th className="py-2 pr-4">QC</th>
                    <th className="py-2">Recorded</th>
                  </tr>
                </thead>
                <tbody>
                  {episodes.map((ep) => (
                    <EpisodeRow key={ep.id} ep={ep} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
