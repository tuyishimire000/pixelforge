// Activity feed: chronological list of recent events across the system.

import {
  Circle,
  FolderOpen,
  Upload,
  Monitor,
  UserPlus,
  type LucideIcon,
} from "lucide-react";
import { Separator } from "@/components/ui/separator";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { useActivity } from "@/lib/api/dashboard";
import { relativeTime } from "@/lib/format";
import type { ActivityEvent } from "@/lib/types";

// ---- Helpers ----

const EVENT_ICONS: Record<string, LucideIcon> = {
  episode_recorded: Circle,
  collection_assigned: FolderOpen,
  collection_in_progress: FolderOpen,
  collection_completed: FolderOpen,
  collection_paused: FolderOpen,
  collection_cancelled: FolderOpen,
  upload_completed: Upload,
  upload_failed: Upload,
  station_registered: Monitor,
  user_registered: UserPlus,
};

function eventIcon(eventType: string): LucideIcon {
  return EVENT_ICONS[eventType] ?? Circle;
}

// ---- Components ----

function ActivityItem({ event }: { event: ActivityEvent }) {
  const Icon = eventIcon(event.event_type);

  return (
    <div className="flex items-start gap-3 py-3">
      <div className="mt-0.5 rounded-md bg-muted p-1.5">
        <Icon className="h-3.5 w-3.5 text-muted-foreground" />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm leading-snug">{event.message}</p>
        <p className="text-xs text-muted-foreground mt-0.5">
          {relativeTime(event.created_at)}
        </p>
      </div>
    </div>
  );
}

function LoadingSkeleton() {
  return (
    <div className="space-y-4 py-2">
      {Array.from({ length: 5 }).map((_, i) => (
        <div key={i} className="flex items-start gap-3">
          <Skeleton className="h-7 w-7 rounded-md" />
          <div className="flex-1 space-y-1.5">
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-3 w-16" />
          </div>
        </div>
      ))}
    </div>
  );
}

interface ActivityFeedProps {
  limit?: number;
}

export function ActivityFeed({ limit = 30 }: ActivityFeedProps) {
  const { data: events, isLoading } = useActivity(limit);

  if (isLoading) {
    return <LoadingSkeleton />;
  }

  if (!events || events.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-8 text-muted-foreground">
        <Circle className="size-8 mb-2 opacity-40" />
        <p className="text-sm">No recent activity.</p>
      </div>
    );
  }

  return (
    <ScrollArea className="h-[480px]">
      <div className="divide-y divide-border">
        {events.map((event, idx) => (
          <ActivityItem key={event.id ?? idx} event={event} />
        ))}
      </div>
    </ScrollArea>
  );
}
