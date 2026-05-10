import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import {
  AlertTriangle,
  CheckCircle2,
  TrendingUp,
  TrendingDown,
  MessageSquare,
} from "lucide-react";
import { TimeAgo } from "@/components/ui/time-ago";

// ---- Types ----

interface QcFeedbackItem {
  episode_id: string;
  episode_index: number;
  collection_name: string;
  task_name: string;
  qc_status: string;
  notes: string | null;
  reviewer_name: string | null;
  reviewed_at: string | null;
  metrics: Record<string, number>;
}

interface QcFeedbackResponse {
  summary: {
    approved: number;
    rejected: number;
    flagged: number;
    needs_review: number;
    total_reviewed: number;
    pass_rate: number | null;
  };
  feedback: QcFeedbackItem[];
}

// ---- Helpers ----

function useMyQcFeedback() {
  return useQuery({
    queryKey: ["me", "qc-feedback"],
    queryFn: () => apiClient.get<QcFeedbackResponse>("/api/v1/me/qc-feedback"),
  });
}

function metricLabel(key: string): string {
  const labels: Record<string, string> = {
    hz_variance: "Hz variance",
    dropped_frames: "Dropped frames",
    frozen_frame_count: "Frozen frames",
    idle_frame_count: "Idle frames",
    mean_jerk: "Mean jerk",
    max_jerk: "Max jerk",
    alignment_score: "Alignment",
    duration_zscore: "Duration z-score",
  };
  return labels[key] ?? key;
}

// ---- Main component ----

export function OperatorQcDashboard() {
  const { data, isLoading } = useMyQcFeedback();

  if (isLoading) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-serif font-bold">My Quality</h1>
          <p className="text-muted-foreground mt-1">Loading your QC stats...</p>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Card key={i}>
              <CardContent className="pt-6">
                <Skeleton className="h-8 w-20" />
                <Skeleton className="h-4 w-24 mt-2" />
              </CardContent>
            </Card>
          ))}
        </div>
      </div>
    );
  }

  const summary = data?.summary;
  const feedback = data?.feedback ?? [];
  const passRate = summary?.pass_rate ?? null;
  const totalReviewed = summary?.total_reviewed ?? 0;

  // Generate improvement suggestions based on feedback patterns
  const suggestions: string[] = [];
  if (feedback.length > 0) {
    const metricFrequency: Record<string, number> = {};
    for (const item of feedback) {
      for (const key of Object.keys(item.metrics)) {
        metricFrequency[key] = (metricFrequency[key] ?? 0) + 1;
      }
    }
    const sorted = Object.entries(metricFrequency).sort((a, b) => b[1] - a[1]);
    for (const [key, count] of sorted.slice(0, 3)) {
      if (key === "dropped_frames" || key === "frozen_frame_count") {
        suggestions.push(`${count} episode${count > 1 ? "s" : ""} flagged for ${metricLabel(key).toLowerCase()} — check camera connections and lighting.`);
      } else if (key === "idle_frame_count") {
        suggestions.push(`${count} episode${count > 1 ? "s" : ""} had excessive idle time — try to stay active during recording.`);
      } else if (key === "mean_jerk" || key === "max_jerk") {
        suggestions.push(`${count} episode${count > 1 ? "s" : ""} flagged for high jerk — aim for smoother, more deliberate movements.`);
      } else if (key === "duration_zscore") {
        suggestions.push(`${count} episode${count > 1 ? "s" : ""} had unusual duration — try to stay consistent with the expected episode length.`);
      } else if (key === "alignment_score") {
        suggestions.push(`${count} episode${count > 1 ? "s" : ""} had low alignment — double-check robot calibration before recording.`);
      } else if (key === "hz_variance") {
        suggestions.push(`${count} episode${count > 1 ? "s" : ""} had Hz variance issues — ensure stable network connection during recording.`);
      }
    }
  }

  if (passRate !== null && passRate < 0.8 && totalReviewed >= 5) {
    suggestions.push("Your pass rate is below 80%. Focus on the specific feedback below to improve.");
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-serif font-bold">My Quality</h1>
        <p className="text-muted-foreground mt-1">
          Your recording quality overview and reviewer feedback.
        </p>
      </div>

      {/* Summary cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="size-4 text-emerald-500" />
              <span className="text-2xl font-bold">
                {passRate !== null ? `${Math.round(passRate * 100)}%` : "—"}
              </span>
            </div>
            <p className="text-sm text-muted-foreground mt-1">Pass Rate</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <TrendingUp className="size-4 text-emerald-500" />
              <span className="text-2xl font-bold">{summary?.approved ?? 0}</span>
            </div>
            <p className="text-sm text-muted-foreground mt-1">Approved</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <TrendingDown className="size-4 text-red-500" />
              <span className="text-2xl font-bold">{summary?.rejected ?? 0}</span>
            </div>
            <p className="text-sm text-muted-foreground mt-1">Rejected</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <AlertTriangle className="size-4 text-orange-500" />
              <span className="text-2xl font-bold">{summary?.flagged ?? 0}</span>
            </div>
            <p className="text-sm text-muted-foreground mt-1">Flagged</p>
          </CardContent>
        </Card>
      </div>

      {/* Pass rate bar */}
      {totalReviewed > 0 && (
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-medium">Overall Quality</span>
              <span className="text-sm text-muted-foreground">
                {summary?.approved ?? 0} / {totalReviewed} episodes approved
              </span>
            </div>
            <div className="flex h-3 w-full overflow-hidden rounded-full bg-muted">
              {(summary?.approved ?? 0) > 0 && (
                <div
                  className="bg-emerald-500 transition-all"
                  style={{ width: `${((summary?.approved ?? 0) / totalReviewed) * 100}%` }}
                />
              )}
              {(summary?.rejected ?? 0) > 0 && (
                <div
                  className="bg-red-500 transition-all"
                  style={{ width: `${((summary?.rejected ?? 0) / totalReviewed) * 100}%` }}
                />
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Improvement suggestions */}
      {suggestions.length > 0 && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base flex items-center gap-2">
              <TrendingUp className="size-4 text-highlight" />
              Suggestions for Improvement
            </CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2">
              {suggestions.map((s, i) => (
                <li key={i} className="flex gap-2 text-sm">
                  <span className="text-muted-foreground shrink-0">•</span>
                  <span>{s}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}

      {/* Recent feedback on rejected/flagged episodes */}
      <div>
        <h2 className="text-lg font-semibold mb-3">Recent Feedback</h2>
        {feedback.length === 0 ? (
          <Card>
            <CardContent className="flex flex-col items-center justify-center py-12 text-center">
              <CheckCircle2 className="size-10 text-emerald-500/40 mb-3" />
              <h3 className="text-base font-medium">No issues found</h3>
              <p className="text-sm text-muted-foreground mt-1">
                All your reviewed episodes look good. Keep it up!
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-3">
            {feedback.map((item) => (
              <Card key={item.episode_id}>
                <CardContent className="pt-4 pb-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 mb-1">
                        <Badge
                          variant="chip"
                          className={
                            item.qc_status === "rejected"
                              ? "bg-destructive/20 text-destructive"
                              : "bg-orange-500/20 text-orange-600 dark:text-orange-400"
                          }
                        >
                          {item.qc_status === "rejected" ? "✗ Rejected" : "🚩 Flagged"}
                        </Badge>
                        <span className="text-sm text-muted-foreground">
                          Episode #{item.episode_index}
                        </span>
                      </div>
                      <p className="text-sm font-medium">
                        {item.task_name} — {item.collection_name}
                      </p>
                      {item.notes && (
                        <div className="mt-2 flex gap-2 text-sm bg-muted/50 rounded-md px-3 py-2">
                          <MessageSquare className="size-4 text-muted-foreground shrink-0 mt-0.5" />
                          <span>{item.notes}</span>
                        </div>
                      )}
                      {Object.keys(item.metrics).length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-2">
                          {Object.entries(item.metrics).map(([key, value]) => (
                            <Badge key={key} variant="inline" className="text-xs">
                              {metricLabel(key)}: {typeof value === "number" ? (Number.isInteger(value) ? value : value.toFixed(2)) : value}
                            </Badge>
                          ))}
                        </div>
                      )}
                    </div>
                    <div className="text-xs text-muted-foreground text-right shrink-0">
                      {item.reviewer_name && <p>{item.reviewer_name}</p>}
                      {item.reviewed_at && <TimeAgo date={item.reviewed_at} />}
                    </div>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
