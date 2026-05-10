// Operator dashboard: personal stats, assignments, and recent episodes.

import { useNavigate } from "react-router-dom";
import { Circle, Clock, CheckCircle2, ListChecks, Eye, ArrowRight, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { useMyStats, useMyAssignments, useMyEpisodes, useMyQcAssignmentsDashboard } from "@/lib/api/me";
import { useMyReviewProgress } from "@/lib/api/ego";

/* ─── helpers ─── */

function formatDuration(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

function qcColor(rate: number): string {
  if (rate >= 0.9) return "text-green-600";
  if (rate >= 0.7) return "text-yellow-600";
  return "text-red-600";
}

function qcBadge(
  qc: { status: string } | null | undefined,
): { label: string; className: string } {
  if (!qc) return { label: "—", className: "text-muted-foreground" };
  switch (qc.status) {
    case "approved":
      return { label: "✓ approved", className: "bg-green-100 text-green-800" };
    case "rejected":
      return { label: "✗ rejected", className: "bg-red-100 text-red-800" };
    case "needs_review":
      return { label: "🔍 needs review", className: "bg-blue-100 text-blue-800" };
    case "flagged":
      return { label: "🚩 flagged", className: "bg-orange-100 text-orange-800" };
    default:
      return { label: qc.status, className: "" };
  }
}

/* ─── stat card ─── */

interface StatCardProps {
  icon: LucideIcon;
  label: string;
  value: string | number;
  subtext: string;
  isLoading: boolean;
  valueClass?: string;
}

function StatCard({
  icon: Icon,
  label,
  value,
  subtext,
  isLoading,
  valueClass,
}: StatCardProps) {
  return (
    <Card>
      <CardContent className="pt-0">
        <div className="flex items-center gap-3">
          <div className="rounded-lg bg-muted p-2.5">
            <Icon className="h-5 w-5 text-muted-foreground" />
          </div>
          <div className="space-y-0.5">
            <p className="text-sm text-muted-foreground">{label}</p>
            {isLoading ? (
              <Skeleton className="h-8 w-16" />
            ) : (
              <p
                className={`text-3xl font-serif font-bold tracking-tight ${valueClass ?? ""}`}
              >
                {value}
              </p>
            )}
            <p className="text-xs text-muted-foreground">{subtext}</p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

/* ─── helpers ─── */

function formatReviewTime(secs: number): string {
  if (secs <= 0) return "0s";
  if (secs < 60) return `${Math.round(secs)}s`;
  const m = Math.floor(secs / 60);
  const s = Math.round(secs % 60);
  return s > 0 ? `${m}m ${s}s` : `${m}m`;
}

/* ─── ego review card ─── */

function EgoReviewCard() {
  const navigate = useNavigate();
  const { data: progress, isLoading } = useMyReviewProgress();

  if (isLoading) return null;

  const remaining = progress?.remaining ?? 0;
  if (remaining === 0 && (progress?.total_reviewed ?? 0) === 0) return null;

  const hasToday = (progress?.today_reviewed ?? 0) > 0;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="rounded-lg bg-blue-500/10 p-2.5">
            <Eye className="h-5 w-5 text-blue-500" />
          </div>
          <div>
            <CardTitle className="text-base">Ego Segment Review</CardTitle>
            <p className="text-xs text-muted-foreground">
              {remaining > 0
                ? `${remaining} episode${remaining !== 1 ? "s" : ""} in queue`
                : "All caught up"}
            </p>
          </div>
        </div>
        <Button variant="highlight" size="sm" onClick={() => navigate("/ego/segment")}>
          {remaining > 0 ? "Start reviewing" : "Check queue"}
          <ArrowRight className="size-3.5 ml-1" />
        </Button>
      </CardHeader>
      <CardContent>
        {hasToday && (
          <div className="grid grid-cols-4 gap-4 mb-4">
            <div>
              <p className="text-2xl font-serif font-bold text-emerald-600 tabular-nums">
                {progress!.today_reviewed}
              </p>
              <p className="text-xs text-muted-foreground">reviewed today</p>
            </div>
            <div>
              <p className="text-2xl font-serif font-bold tabular-nums">
                {progress!.today_segments}
              </p>
              <p className="text-xs text-muted-foreground">segments today</p>
            </div>
            <div>
              <p className="text-2xl font-serif font-bold tabular-nums">
                {progress!.today_avg_seconds_per_episode != null
                  ? formatReviewTime(progress!.today_avg_seconds_per_episode)
                  : "--"}
              </p>
              <p className="text-xs text-muted-foreground">avg / episode</p>
            </div>
            <div>
              <p className="text-2xl font-serif font-bold tabular-nums">
                {progress!.today_episodes_per_hour != null
                  ? `${progress!.today_episodes_per_hour}/hr`
                  : "--"}
              </p>
              <p className="text-xs text-muted-foreground">throughput</p>
            </div>
          </div>
        )}
        {(progress?.total_reviewed ?? 0) > 0 && (
          <div className="flex items-center gap-4 text-xs text-muted-foreground">
            <span>All time: {progress!.total_reviewed} reviewed</span>
            <span>{progress!.passed} passed</span>
            <span>{progress!.rejected} rejected</span>
            <span>{progress!.segments_created} segments</span>
            {progress!.avg_seconds_per_episode != null && (
              <span>avg {formatReviewTime(progress!.avg_seconds_per_episode)}/ep</span>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

/* ─── operator overview ─── */

export function OperatorOverview() {
  const navigate = useNavigate();
  const { data: stats, isLoading: statsLoading } = useMyStats();
  const { data: assignments, isLoading: assignLoading } = useMyAssignments();
  const { data: qcSummaries, isLoading: qcLoading } = useMyQcAssignmentsDashboard();
  const { data: episodes, isLoading: epsLoading } = useMyEpisodes();

  const recentEps = (episodes ?? []).slice(0, 10);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-serif font-bold">Dashboard</h1>
        <p className="text-muted-foreground mt-1">
          Your performance and assignments.
        </p>
      </div>

      {/* Row 1: Stats */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          icon={Circle}
          label="Episodes Today"
          value={stats?.episodes.today ?? 0}
          subtext={`${stats?.episodes.total ?? 0} total`}
          isLoading={statsLoading}
          valueClass="text-blue-600"
        />
        <StatCard
          icon={ListChecks}
          label="This Week"
          value={stats?.episodes.this_week ?? 0}
          subtext={`${stats?.episodes.discarded ?? 0} discarded`}
          isLoading={statsLoading}
        />
        <StatCard
          icon={CheckCircle2}
          label="QC Pass Rate"
          value={
            stats ? `${Math.round(stats.qc.pass_rate * 100)}%` : "—"
          }
          subtext={
            stats ? `${stats.qc.passed}/${stats.qc.total} approved` : ""
          }
          isLoading={statsLoading}
          valueClass={stats ? qcColor(stats.qc.pass_rate) : undefined}
        />
        <StatCard
          icon={Clock}
          label="Recording Time"
          value={stats ? formatDuration(stats.duration.total_secs) : "—"}
          subtext={
            stats
              ? `avg ${formatDuration(stats.duration.average_secs)}/ep`
              : ""
          }
          isLoading={statsLoading}
        />
      </div>

      {/* Row 2: Active Assignments */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Active Assignments</CardTitle>
          <button
            onClick={() => navigate("/my/assignments")}
            className="text-sm text-muted-foreground hover:underline"
          >
            View all →
          </button>
        </CardHeader>
        <CardContent>
          {assignLoading || qcLoading ? (
            <div className="space-y-3">
              {[1, 2].map((i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          ) : !assignments?.length && !qcSummaries?.length ? (
            <p className="text-sm text-muted-foreground">
              No assignments yet.
            </p>
          ) : (
            <div className="space-y-4">
              {assignments?.slice(0, 5).map((a) => {
                const pct =
                  a.target_episodes > 0
                    ? Math.min(100, Math.round(
                        (a.completed_episodes / a.target_episodes) * 100,
                      ))
                    : 0;
                return (
                  <div
                    key={a.id}
                    className="flex flex-col gap-1.5 cursor-pointer hover:bg-muted/50 rounded-lg p-2 -mx-2 transition-colors"
                    onClick={() => navigate(`/my/assignments/${a.id}`)}
                  >
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="font-medium text-sm">
                          {a.task.name}
                        </span>
                        {a.name && (
                          <span className="text-muted-foreground text-sm">
                            {" "}
                            — {a.name}
                          </span>
                        )}
                      </div>
                      <Badge variant="pill">{a.status}</Badge>
                    </div>
                    <div className="flex items-center gap-3">
                      <Progress value={pct} className="flex-1 h-2" />
                      <span className="text-xs text-muted-foreground w-20 text-right">
                        {a.completed_episodes}/{a.target_episodes} ({pct}%)
                      </span>
                    </div>
                  </div>
                );
              })}
              {qcSummaries?.filter((s) => s.pending_count > 0).map((s) => {
                const pct =
                  s.total_assigned > 0
                    ? Math.round((s.reviewed_count / s.total_assigned) * 100)
                    : 0;
                return (
                  <div
                    key={`qc-${s.collection_id}`}
                    className="flex flex-col gap-1.5 cursor-pointer hover:bg-muted/50 rounded-lg p-2 -mx-2 transition-colors"
                    onClick={() => navigate(`/my/assignments/qc/${s.collection_id}`)}
                  >
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="font-medium text-sm">
                          {s.task_name}
                        </span>
                        {s.collection_name && s.collection_name !== s.task_name && (
                          <span className="text-muted-foreground text-sm">
                            {" "}
                            — {s.collection_name}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <Badge variant="pill">QC Review</Badge>
                        <Badge variant="pill" className="bg-orange-500/10 text-orange-600 dark:text-orange-400">
                          {s.pending_count} pending
                        </Badge>
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <Progress value={pct} className="flex-1 h-2" />
                      <span className="text-xs text-muted-foreground w-28 text-right">
                        {s.reviewed_count}/{s.total_assigned} reviewed
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Row 2.5: Ego Segment Review */}
      <EgoReviewCard />

      {/* Row 3: Recent Episodes */}
      <Card>
        <CardHeader>
          <CardTitle>Recent Episodes</CardTitle>
        </CardHeader>
        <CardContent>
          {epsLoading ? (
            <Skeleton className="h-40 w-full" />
          ) : !recentEps.length ? (
            <p className="text-sm text-muted-foreground">
              No episodes recorded yet.
            </p>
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
                  {recentEps.map((ep) => {
                    const qc = qcBadge(ep.qc);
                    return (
                      <tr key={ep.id} className="border-b last:border-0">
                        <td className="py-2 pr-4 font-mono">
                          {ep.episode_index}
                        </td>
                        <td className="py-2 pr-4">
                          <Badge variant="inline">{ep.status}</Badge>
                        </td>
                        <td className="py-2 pr-4">
                          {ep.duration_secs != null
                            ? `${ep.duration_secs.toFixed(1)}s`
                            : "—"}
                        </td>
                        <td className="py-2 pr-4">
                          <Badge variant="inline" className={qc.className}>{qc.label}</Badge>
                        </td>
                        <td className="py-2 text-muted-foreground">
                          {ep.created_at
                            ? new Date(ep.created_at).toLocaleString()
                            : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
