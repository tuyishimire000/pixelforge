/**
 * Tasks page — list-detail split view.
 *
 * Left panel: task list with rich cards (description, objects, compat badge).
 * Right panel: full task detail when a collection is previewed.
 * Previewing is read-only (no Rust task context set).
 */

import { useEffect } from "react";
import { useTaskStore } from "@/stores/taskStore";
import { TaskList } from "@/components/task-list";
import { TaskDetailPanel } from "@/components/task-detail-panel";
import { ClipboardList } from "lucide-react";

export function TasksPage() {
  const previewedCollectionId = useTaskStore((s) => s.previewedCollectionId);
  const previewedTask = useTaskStore((s) => s.previewedTask);
  const previewLoading = useTaskStore((s) => s.previewLoading);
  const collections = useTaskStore((s) => s.collections);
  const fetchCollections = useTaskStore((s) => s.fetchCollections);

  // Find the previewed collection object
  const previewedCollection = previewedCollectionId
    ? collections.find((c) => c.id === previewedCollectionId) ?? null
    : null;

  useEffect(() => {
    fetchCollections();
  }, [fetchCollections]);

  return (
    <div className="flex h-full">
      {/* Left: task list */}
      <aside className="w-72 flex-shrink-0 overflow-y-auto py-3 border-r border-border space-y-4">
        <TaskList />
      </aside>

      {/* Right: task detail or empty state */}
      <div className="flex-1 min-w-0 overflow-y-auto p-6">
        {previewLoading ? (
          <div className="flex items-center justify-center h-full">
            <p className="text-sm text-muted-foreground">Loading task details...</p>
          </div>
        ) : previewedCollection && previewedTask ? (
          <TaskDetailPanel
            collection={previewedCollection}
            task={previewedTask}
          />
        ) : (
          <div className="flex items-center justify-center h-full">
            <div className="text-center">
              <ClipboardList className="size-10 text-muted-foreground mx-auto mb-3" />
              <p className="text-muted-foreground text-lg font-medium">
                Select a task
              </p>
              <p className="text-muted-foreground/70 mt-1 text-sm">
                Choose a collection from the list to see details.
              </p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
