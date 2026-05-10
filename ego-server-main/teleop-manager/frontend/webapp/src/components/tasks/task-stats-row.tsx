// Stats cards row for task detail page (adapts to QC vs data-collection tasks).

import {
  CheckCircle2,
  Circle,
  Clock,
  FolderOpen,
  ShieldCheck,
  Users,
  type LucideIcon,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useTaskStats, useTaskReviewers } from "@/lib/api/tasks";

interface StatCardProps {
  icon: LucideIcon;
  label: string;
  value: string | number;
  subtext: string;
  isLoading: boolean;
}

function StatCard({ icon: Icon, label, value, subtext, isLoading }: StatCardProps) {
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
              <p className="text-3xl font-serif font-bold tracking-tight">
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

export function TaskStatsRow({ taskId, taskType }: { taskId: string; taskType: string }) {
  const { data: stats, isLoading: statsLoading } = useTaskStats(taskId);
  const isQcTask = taskType === "qc_review";
  const { data: reviewerData, isLoading: reviewersLoading } = useTaskReviewers(
    isQcTask ? taskId : undefined,
  );

  const episodePercent =
    stats && stats.episodes.target > 0
      ? Math.round((stats.episodes.completed / stats.episodes.target) * 100)
      : 0;

  const activeCollections = stats
    ? (stats.collections.by_status.in_progress ?? 0) +
      (stats.collections.by_status.assigned ?? 0)
    : 0;

  if (isQcTask) {
    return (
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          icon={Users}
          label="Reviewers"
          value={reviewerData?.reviewers.length ?? 0}
          subtext="assigned"
          isLoading={reviewersLoading}
        />
        <StatCard
          icon={Clock}
          label="Pending"
          value={stats ? (stats.qc.needs_review + stats.qc.flagged) : 0}
          subtext={
            statsLoading
              ? ""
              : `${stats?.qc.needs_review ?? 0} needs review, ${stats?.qc.flagged ?? 0} flagged`
          }
          isLoading={statsLoading}
        />
        <StatCard
          icon={CheckCircle2}
          label="Reviewed"
          value={stats ? (stats.qc.approved + stats.qc.rejected) : 0}
          subtext={
            statsLoading
              ? ""
              : `${stats?.qc.approved ?? 0} approved, ${stats?.qc.rejected ?? 0} rejected`
          }
          isLoading={statsLoading}
        />
        <StatCard
          icon={ShieldCheck}
          label="Pass Rate"
          value={
            stats && (stats.qc.approved + stats.qc.rejected) > 0
              ? `${Math.round(stats.qc.pass_rate * 100)}%`
              : "N/A"
          }
          subtext={
            statsLoading ? "" : `${stats?.qc.total ?? 0} total episodes`
          }
          isLoading={statsLoading}
        />
      </div>
    );
  }

  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      <StatCard
        icon={FolderOpen}
        label="Collections"
        value={stats ? activeCollections : 0}
        subtext={statsLoading ? "" : `of ${stats?.collections.total ?? 0} total`}
        isLoading={statsLoading}
      />
      <StatCard
        icon={Circle}
        label="Episodes"
        value={stats?.episodes.completed ?? 0}
        subtext={
          statsLoading
            ? ""
            : `of ${stats?.episodes.target ?? 0} target (${episodePercent}%)`
        }
        isLoading={statsLoading}
      />
      <StatCard
        icon={ShieldCheck}
        label="QC Pass Rate"
        value={stats ? `${Math.round(stats.qc.pass_rate * 100)}%` : "0%"}
        subtext={
          statsLoading
            ? ""
            : stats && stats.qc.flagged > 0
              ? `${stats.qc.flagged} flagged`
              : `${stats?.qc.total ?? 0} checked`
        }
        isLoading={statsLoading}
      />
      <StatCard
        icon={Users}
        label="Operators"
        value={stats?.operators ?? 0}
        subtext={
          statsLoading
            ? ""
            : `${stats?.stations ?? 0} ${(stats?.stations ?? 0) === 1 ? "station" : "stations"}`
        }
        isLoading={statsLoading}
      />
    </div>
  );
}
