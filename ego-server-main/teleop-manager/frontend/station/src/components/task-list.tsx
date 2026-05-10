/**
 * Task list -- shows assigned collections grouped by priority.
 *
 * Groups collections into "High Priority" (priority >= 2) and "Normal"
 * sections. Each collection renders as a compact row. Includes loading
 * skeletons, offline-aware empty states, and a cache banner.
 */

import { useEffect, useMemo, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { useTaskStore } from "@/stores/taskStore";
import { TaskCard } from "@/components/task-card";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { commands, EVENTS } from "@/lib/tauri";
import type { CollectionResponse, ApiConnectivity } from "@/lib/tauri";

// ---------------------------------------------------------------------------
// Priority grouping
// ---------------------------------------------------------------------------

interface PriorityGroup {
  label: string;
  collections: CollectionResponse[];
}

function groupByPriority(collections: CollectionResponse[]): PriorityGroup[] {
  const high: CollectionResponse[] = [];
  const normal: CollectionResponse[] = [];

  for (const c of collections) {
    if (c.priority >= 2) {
      high.push(c);
    } else {
      normal.push(c);
    }
  }

  const groups: PriorityGroup[] = [];
  if (high.length > 0) groups.push({ label: "High Priority", collections: high });
  if (normal.length > 0) groups.push({ label: "Normal", collections: normal });
  return groups;
}

// ---------------------------------------------------------------------------
// Loading skeleton
// ---------------------------------------------------------------------------

function TaskListSkeleton() {
  return (
    <div className="space-y-1">
      {[1, 2, 3, 4, 5].map((i) => (
        <Skeleton key={i} className="h-9 w-full" />
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Empty state
// ---------------------------------------------------------------------------

function TaskListEmpty({ offline }: { offline: boolean }) {
  if (offline) {
    return (
      <div className="flex flex-col items-center justify-center py-12 text-center">
        <p className="text-muted-foreground text-lg font-medium">
          Offline
        </p>
        <p className="text-muted-foreground/70 mt-1 text-sm">
          Connect to the network to load tasks.
        </p>
      </div>
    );
  }
  return (
    <div className="flex flex-col items-center justify-center py-12 text-center">
      <p className="text-muted-foreground text-lg font-medium">
        No tasks assigned
      </p>
      <p className="text-muted-foreground/70 mt-1 text-sm">
        Ask your manager to assign a collection.
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function TaskList() {
  const collections = useTaskStore((s) => s.collections);
  const isLoading = useTaskStore((s) => s.isLoading);
  const error = useTaskStore((s) => s.error);
  const isCached = useTaskStore((s) => s.isCached);
  const fetchCollections = useTaskStore((s) => s.fetchCollections);

  // Track connectivity for offline-aware empty state
  const [online, setOnline] = useState(true);
  useEffect(() => {
    commands.getConnectivity().then((c) => setOnline(c.online)).catch(() => {});
    const unsub = listen<ApiConnectivity>(EVENTS.CONNECTIVITY_CHANGED, (event) => {
      setOnline(event.payload.online);
    });
    return () => { unsub.then((fn) => fn()); };
  }, []);

  useEffect(() => {
    fetchCollections();
  }, [fetchCollections]);

  // Eagerly fetch task details for all collections so cards show description/objects
  useEffect(() => {
    const details = useTaskStore.getState().taskDetails;
    for (const c of collections) {
      if (!details[c.task_id]) {
        commands.getTaskDetails(c.task_id).then((detail) => {
          useTaskStore.setState((s) => ({
            taskDetails: { ...s.taskDetails, [c.task_id]: detail },
          }));
        }).catch(() => {}); // Non-fatal
      }
    }
  }, [collections]);

  const groups = useMemo(() => groupByPriority(collections), [collections]);

  if (isLoading && collections.length === 0) {
    return <TaskListSkeleton />;
  }

  if (!isLoading && collections.length === 0) {
    return <TaskListEmpty offline={!online} />;
  }

  return (
    <div className="space-y-6">
      {error && (
        <Alert variant="error">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {isCached && !online && (
        <Alert variant="warning">
          <AlertDescription>Offline — showing cached tasks</AlertDescription>
        </Alert>
      )}

      {groups.map((group) => (
        <section key={group.label}>
          <h3 className="text-muted-foreground mb-1 text-[11px] font-semibold uppercase tracking-wider px-3">
            {group.label}
          </h3>
          <div className="space-y-0.5">
            {group.collections.map((collection) => (
              <TaskCard key={collection.id} collection={collection} />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
