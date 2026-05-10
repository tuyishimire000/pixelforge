// Admin dashboard: fleet metrics, collections progress, QC, leaderboard, alerts.

import { useNavigate } from "react-router-dom";
import { Circle, CheckCircle2, FolderOpen, Monitor, RotateCcw } from "lucide-react";
import { ActivityFeed } from "@/components/dashboard/activity-feed";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { TimeAgo } from "@/components/ui/time-ago";
import { useOverview, useAdminSummary } from "@/lib/api/dashboard";
import { useUpdateCollection } from "@/lib/api/collections";
import { useReviewerStats, type ReviewerStat } from "@/lib/api/ego";

/* ─── helpers ─── */

const ALERT_ICONS: Record<string, string> = {
  users_pending: "👤",
  uploads_failed: "⬆️",
  episodes_flagged: "🚩",
  stations_pending: "📡",
  collections_completed: "✅",
};

function ReOpenButton({ collectionId }: { collectionId: string }) {
  const updateCollection = useUpdateCollection();
  return (
    <Button
      variant="outline"
      size="sm"
      className="gap-1.5 shrink-0"
      disabled={updateCollection.isPending}
      onClick={(e) => {
        e.stopPropagation();
        updateCollection.mutate({ id: collectionId, status: "in_progress" });
      }}
    >
      <RotateCcw className="size-3" />
      Reopen
    </Button>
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

/* ─── ego segment review card ─── */

function EgoReviewSection() {
  const { data, isLoading } = useReviewerStats();

  if (isLoading || !data?.reviewers?.length) return null;

  const reviewers = [...data.reviewers].sort(
    (a, b) => (b.today_total ?? 0) - (a.today_total ?? 0),
  );
  const todaySegments = reviewers.reduce((s, r) => s + (r.today_segments ?? 0), 0);

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>Ego Segment Review</CardTitle>
        <div className="flex items-center gap-3 text-sm text-muted-foreground">
          <span>{data.remaining} in queue</span>
          {todaySegments > 0 && <span>{todaySegments} segments today</span>}
        </div>
      </CardHeader>
      <CardContent>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-muted-foreground">
                <th className="py-2 pr-4">Reviewer</th>
                <th className="py-2 pr-4 text-right">Today</th>
                <th className="py-2 pr-4 text-right">All Time</th>
                <th className="py-2 pr-4 text-right">Segments</th>
                <th className="py-2 pr-4 text-right">Avg Time</th>
                <th className="py-2 text-right">Rate</th>
              </tr>
            </thead>
            <tbody>
              {reviewers.map((r: ReviewerStat) => (
                <tr key={r.reviewer_id} className="border-b last:border-0">
                  <td className="py-2 pr-4 font-medium">{r.display_name}</td>
                  <td className={`py-2 pr-4 text-right tabular-nums ${(r.today_total ?? 0) > 0 ? "text-emerald-600 font-medium" : "text-muted-foreground"}`}>
                    {r.today_total || "--"}
                  </td>
                  <td className="py-2 pr-4 text-right tabular-nums">{r.total}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{r.segments_created}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">
                    {r.avg_seconds_per_episode != null ? formatReviewTime(r.avg_seconds_per_episode) : "--"}
                  </td>
                  <td className="py-2 text-right tabular-nums">
                    {r.today_episodes_per_hour != null ? `${r.today_episodes_per_hour}/hr` : "--"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

/* ─── admin overview ─── */

export function AdminOverview() {
  const navigate = useNavigate();
  const { data: overview, isLoading: overviewLoading } = useOverview();
  const { data: summary, isLoading: summaryLoading } = useAdminSummary();

  const isLoading = overviewLoading || summaryLoading;
  const stationTotal = overview?.stations.total ?? 0;
  const stationOnline = summary?.station_health
    ? summary.station_health.online + summary.station_health.idle
    : overview?.stations.active ?? 0;
  const collectionsTotal = overview?.collections.total ?? 0;
  const collectionsActive = overview?.collections.in_progress ?? 0;
  const episodesToday = overview?.episodes.today ?? 0;
  const episodesWeek = summary?.episodes_this_week ?? 0;
  const qcNeedsReview = summary?.qc_summary.needs_review ?? 0;
  const qcFlagged = summary?.qc_summary.flagged ?? 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-serif font-bold">Overview</h1>
        <p className="text-muted-foreground mt-1">
          At-a-glance metrics and recent activity.
        </p>
      </div>

      {/* Row 1: Key Metrics */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card className="cursor-pointer hover:bg-muted/50 transition-colors" onClick={() => navigate("/stations")}>
          <CardContent className="pt-0">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-muted p-2.5">
                <Monitor className="h-5 w-5 text-muted-foreground" />
              </div>
              <div className="space-y-0.5">
                <p className="text-sm text-muted-foreground">Stations Online</p>
                {isLoading ? (
                  <Skeleton className="h-8 w-16" />
                ) : (
                  <div className="flex items-center gap-2">
                    <span className="size-2 rounded-full bg-emerald-500" />
                    <p className="text-3xl font-serif font-bold tracking-tight">
                      {stationOnline}
                    </p>
                  </div>
                )}
                <p className="text-xs text-muted-foreground">of {stationTotal} stations</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="cursor-pointer hover:bg-muted/50 transition-colors" onClick={() => navigate("/collections")}>
          <CardContent className="pt-0">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-muted p-2.5">
                <FolderOpen className="h-5 w-5 text-muted-foreground" />
              </div>
              <div className="space-y-0.5">
                <p className="text-sm text-muted-foreground">Active Collections</p>
                {isLoading ? (
                  <Skeleton className="h-8 w-16" />
                ) : (
                  <p className="text-3xl font-serif font-bold tracking-tight">
                    {collectionsActive}
                  </p>
                )}
                <p className="text-xs text-muted-foreground">of {collectionsTotal} total</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-0">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-muted p-2.5">
                <Circle className="h-5 w-5 text-muted-foreground" />
              </div>
              <div className="space-y-0.5">
                <p className="text-sm text-muted-foreground">Episodes Today</p>
                {isLoading ? (
                  <Skeleton className="h-8 w-16" />
                ) : (
                  <p className="text-3xl font-serif font-bold tracking-tight text-blue-600">
                    {episodesToday}
                  </p>
                )}
                <p className="text-xs text-muted-foreground">{episodesWeek} this week</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="cursor-pointer hover:bg-muted/50 transition-colors" onClick={() => navigate("/qc")}>
          <CardContent className="pt-0">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-muted p-2.5">
                <CheckCircle2 className="h-5 w-5 text-muted-foreground" />
              </div>
              <div className="space-y-0.5">
                <p className="text-sm text-muted-foreground">Needs Review</p>
                {isLoading ? (
                  <Skeleton className="h-8 w-16" />
                ) : (
                  <p className="text-3xl font-serif font-bold tracking-tight">
                    {qcNeedsReview + qcFlagged}
                  </p>
                )}
                <p className="text-xs text-muted-foreground">
                  {qcFlagged > 0 ? `${qcFlagged} flagged` : "none flagged"}
                </p>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Row 2: Collections Progress + QC/Station Health */}
      <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
        {/* Active Collections Progress */}
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Active Collections</CardTitle>
            <button
              onClick={() => navigate("/collections")}
              className="text-sm text-muted-foreground hover:underline"
            >
              View all →
            </button>
          </CardHeader>
          <CardContent>
            {summaryLoading ? (
              <div className="space-y-3">
                {[1, 2, 3].map((i) => (
                  <Skeleton key={i} className="h-14 w-full" />
                ))}
              </div>
            ) : !summary?.top_collections.length ? (
              <p className="text-sm text-muted-foreground">No active collections.</p>
            ) : (
              <div className="space-y-4">
                {summary.top_collections.map((col) => (
                  <div
                    key={col.id}
                    className="cursor-pointer hover:bg-muted/50 rounded-lg p-2 -mx-2 transition-colors"
                    onClick={() => navigate(`/collections/${col.id}`)}
                  >
                    <div className="flex items-center justify-between mb-1.5">
                      <div>
                        <span className="font-medium text-sm">{col.name}</span>
                        <span className="text-muted-foreground text-sm"> · {col.task_name}</span>
                      </div>
                      <span className="text-xs text-muted-foreground">
                        {col.completed_episodes}/{col.target_episodes}
                      </span>
                    </div>
                    <div className="flex items-center gap-3">
                      <Progress value={Math.min(100, col.progress_pct)} className="flex-1 h-2" />
                      <span className={`text-xs font-medium w-10 text-right ${col.progress_pct > 100 ? "text-green-600" : ""}`}>
                        {col.progress_pct}%
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Right column: QC Summary + Station Health */}
        <div className="space-y-6">
          {/* QC Summary */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle>QC Summary</CardTitle>
              <button
                onClick={() => navigate("/qc")}
                className="text-sm text-muted-foreground hover:underline"
              >
                Review →
              </button>
            </CardHeader>
            <CardContent>
              {summaryLoading ? (
                <Skeleton className="h-16 w-full" />
              ) : (
                <div className="space-y-3">
                  <p
                    className={`text-4xl font-serif font-bold tracking-tight ${
                      summary?.qc_summary.pass_rate == null
                        ? "text-muted-foreground"
                        : summary.qc_summary.pass_rate >= 0.9
                          ? "text-green-600"
                          : summary.qc_summary.pass_rate >= 0.7
                            ? "text-yellow-600"
                            : "text-red-600"
                    }`}
                  >
                    {summary?.qc_summary.pass_rate != null
                      ? `${Math.round(summary.qc_summary.pass_rate * 100)}%`
                      : "—"}
                  </p>
                  <p className="text-xs text-muted-foreground">pass rate (human reviewed)</p>
                  <div className="flex gap-2">
                    <Badge variant="chip">{summary?.qc_summary.needs_review ?? 0} needs review</Badge>
                    <Badge variant="chip">{summary?.qc_summary.flagged ?? 0} flagged</Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {summary?.qc_summary.human_reviewed ?? 0} human reviewed
                  </p>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Station Health */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle>Station Health</CardTitle>
              <button
                onClick={() => navigate("/stations")}
                className="text-sm text-muted-foreground hover:underline"
              >
                Manage →
              </button>
            </CardHeader>
            <CardContent>
              {summaryLoading ? (
                <Skeleton className="h-10 w-full" />
              ) : (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                    <span className="inline-flex items-center gap-1.5">
                      <span className="size-2.5 rounded-full bg-emerald-500" />
                      {summary?.station_health.online ?? 0} online
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="size-2.5 rounded-full bg-amber-400" />
                      {summary?.station_health.idle ?? 0} idle
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="size-2.5 rounded-full bg-red-500" />
                      {summary?.station_health.error ?? 0} error
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="size-2.5 rounded-full bg-muted-foreground/40" />
                      {summary?.station_health.offline ?? 0} offline
                    </span>
                  </div>
                  {(summary?.station_health.pending_approval ?? 0) > 0 && (
                    <Badge variant="chip" className="bg-yellow-100 text-yellow-800">
                      {summary!.station_health.pending_approval} pending approval
                    </Badge>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Row 3: Recently Completed Collections */}
      {(summary?.recently_completed?.length ?? 0) > 0 && (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Recently Completed</CardTitle>
            <button
              onClick={() => navigate("/collections?status=completed")}
              className="text-sm text-muted-foreground hover:underline"
            >
              View all →
            </button>
          </CardHeader>
          <CardContent>
            <div className="space-y-3">
              {summary!.recently_completed.map((col: { id: string; name: string; task_name: string; completed_episodes: number; target_episodes: number; completed_at: string | null }) => (
                <div
                  key={col.id}
                  className="flex items-center justify-between cursor-pointer hover:bg-muted/50 rounded-lg p-2 -mx-2 transition-colors"
                  onClick={() => navigate(`/collections/${col.id}`)}
                >
                  <div className="flex items-center gap-3">
                    <CheckCircle2 className="size-4 text-green-600 shrink-0" />
                    <div>
                      <span className="font-medium text-sm">{col.name}</span>
                      <span className="text-muted-foreground text-sm"> · {col.task_name}</span>
                      <p className="text-xs text-muted-foreground">
                        {col.completed_episodes}/{col.target_episodes} episodes
                        {col.completed_at && <> · <TimeAgo date={col.completed_at} /></>}
                      </p>
                    </div>
                  </div>
                  <ReOpenButton collectionId={col.id} />
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Row 3.5: Ego Segment Review */}
      <EgoReviewSection />

      {/* Row 4: Leaderboard + Alerts */}
      <div className="grid gap-6 lg:grid-cols-2">
        {/* Operator Leaderboard */}
        <Card>
          <CardHeader>
            <CardTitle>Operator Leaderboard</CardTitle>
            <p className="text-xs text-muted-foreground">This week</p>
          </CardHeader>
          <CardContent>
            {summaryLoading ? (
              <Skeleton className="h-24 w-full" />
            ) : !summary?.operator_leaderboard.length ? (
              <p className="text-sm text-muted-foreground">No episodes this week.</p>
            ) : (
              <div className="space-y-2">
                {summary.operator_leaderboard.map((op, i) => (
                  <div
                    key={op.user_id}
                    className="flex items-center justify-between py-1.5"
                  >
                    <div className="flex items-center gap-3">
                      <span className="text-sm font-mono text-muted-foreground w-5">
                        {i + 1}.
                      </span>
                      <span className="text-sm font-medium">{op.display_name}</span>
                    </div>
                    <div className="flex items-center gap-4 text-sm">
                      <span>{op.episodes_this_week} eps</span>
                      <span
                        className={`w-12 text-right ${
                          op.qc_pass_rate == null
                            ? "text-muted-foreground"
                            : op.qc_pass_rate >= 0.9
                              ? "text-green-600"
                              : op.qc_pass_rate >= 0.7
                                ? "text-yellow-600"
                                : "text-red-600"
                        }`}
                      >
                        {op.qc_pass_rate != null
                          ? `${Math.round(op.qc_pass_rate * 100)}%`
                          : "—"}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Alerts */}
        <Card>
          <CardHeader>
            <CardTitle>Alerts</CardTitle>
          </CardHeader>
          <CardContent>
            {summaryLoading ? (
              <Skeleton className="h-16 w-full" />
            ) : !summary?.alerts.length ? (
              <p className="text-sm text-green-600">All clear ✓</p>
            ) : (
              <div className="space-y-2">
                {summary.alerts.map((alert) => (
                  <div
                    key={alert.type}
                    className="flex items-center justify-between cursor-pointer hover:bg-muted/50 rounded-lg p-2 -mx-2 transition-colors"
                    onClick={() => navigate(alert.link)}
                  >
                    <span className="text-sm">
                      {ALERT_ICONS[alert.type] ?? "⚠️"} {alert.message}
                    </span>
                    <span className="text-xs text-muted-foreground">→</span>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Row 4: Activity Feed */}
      <Card>
        <CardHeader>
          <CardTitle>Recent Activity</CardTitle>
        </CardHeader>
        <CardContent>
          <ActivityFeed />
        </CardContent>
      </Card>
    </div>
  );
}
