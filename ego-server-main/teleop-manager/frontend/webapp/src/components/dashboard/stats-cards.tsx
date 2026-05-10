// Stats cards grid: stations online, active collections, episodes today, uploads pending.

import { useNavigate } from "react-router-dom";
import { Monitor, FolderOpen, Circle, Upload, type LucideIcon } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useOverview } from "@/lib/api/dashboard";

interface StatCardProps {
  icon: LucideIcon;
  label: string;
  value: number | undefined;
  subtext: string;
  isLoading: boolean;
  onClick?: () => void;
}

function StatCard({ icon: Icon, label, value, subtext, isLoading, onClick }: StatCardProps) {
  return (
    <Card className={onClick ? "cursor-pointer hover:bg-muted/50 transition-colors" : ""} onClick={onClick}>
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
                {value ?? 0}
              </p>
            )}
            <p className="text-xs text-muted-foreground">{subtext}</p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export function StatsCards() {
  const navigate = useNavigate();
  const { data, isLoading } = useOverview();

  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      <StatCard
        icon={Monitor}
        label="Stations Online"
        value={data?.stations.active}
        subtext={isLoading ? "" : `of ${data?.stations.total ?? 0} stations`}
        isLoading={isLoading}
        onClick={() => navigate("/stations")}
      />
      <StatCard
        icon={FolderOpen}
        label="Active Collections"
        value={data?.collections.in_progress}
        subtext={isLoading ? "" : `of ${data?.collections.total ?? 0} total`}
        isLoading={isLoading}
        onClick={() => navigate("/collections")}
      />
      <StatCard
        icon={Circle}
        label="Episodes Today"
        value={data?.episodes.today}
        subtext={isLoading ? "" : `${data?.episodes.completed ?? 0} completed overall`}
        isLoading={isLoading}
      />
      <StatCard
        icon={Upload}
        label="Uploads Pending"
        value={data?.uploads.pending}
        subtext={
          isLoading
            ? ""
            : data?.uploads.failed
              ? `${data.uploads.failed} failed`
              : "all healthy"
        }
        isLoading={isLoading}
        onClick={() => navigate("/uploads")}
      />
    </div>
  );
}
