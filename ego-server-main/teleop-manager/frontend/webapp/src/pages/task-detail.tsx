// Task detail page — orchestrates sub-components for header, stats, details,
// assignments, collections, dataset, and config history.
// Uses tabbed navigation with URL-persisted ?tab= param.

import { useState, lazy, Suspense } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { useTask, useTaskConfigHistory } from "@/lib/api/tasks";
import { AssignmentConfigSection, AssignmentSettingsCard } from "@/components/tasks/assignment-config";
import { AnnotationTab } from "@/components/tasks/annotation-tab";
import { TaskCollectionsTable } from "@/components/tasks/task-collections-table";
import { BatchCreateDialog } from "@/components/collections/batch-create-dialog";
import { TaskWizard } from "@/components/tasks/task-wizard";
import { TaskDetailHeader } from "@/components/tasks/task-detail-header";
import { TaskStatsRow } from "@/components/tasks/task-stats-row";
import { QcDetailsCard } from "@/components/tasks/qc-details-card";
import { EvalConfigCard } from "@/components/tasks/eval-config-card";
import { DataCollectionDetailsCard } from "@/components/tasks/data-collection-details-card";
import { QcReviewersSection } from "@/components/tasks/qc-reviewers-section";
import { QcTab } from "@/components/tasks/qc-tab";
import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import type { RobotConfig } from "@/lib/robot-config";

const DataTab = lazy(() =>
  import("@/components/data-explorer/data-tab").then((m) => ({
    default: m.DataTab,
  })),
);

// Data-collection / dagger / model-eval tabs
const DC_TABS = ["overview", "collections", "qc", "annotations", "data"] as const;
// QC-review task tabs (legacy)
const QC_TABS = ["overview", "qc-reviewers"] as const;
type TabValue = (typeof DC_TABS)[number] | (typeof QC_TABS)[number];

const TAB_LABELS: Record<string, string> = {
  overview: "Overview",
  collections: "Collections",
  qc: "QC",
  annotations: "Annotations",
  data: "Data",
  "qc-reviewers": "QC Reviewers",
};

export function TaskDetailPage() {
  const { taskId } = useParams<{ taskId: string }>();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [batchCreateOpen, setBatchCreateOpen] = useState(false);
  const [duplicateOpen, setDuplicateOpen] = useState(false);
  const { data: task, isLoading: taskLoading } = useTask(taskId ?? null);
  const { data: configHistory } = useTaskConfigHistory(taskId);
  const isQcTask = task?.task_type === "qc_review";
  const isEvalTask = task?.task_type === "model_eval";

  const tabs = isQcTask ? QC_TABS : DC_TABS;
  const currentTab = ((tabs as readonly string[]).includes(searchParams.get("tab") ?? "")
    ? searchParams.get("tab")!
    : "overview") as TabValue;

  useBreadcrumb(
    task
      ? [{ label: "Tasks", href: "/tasks" }, { label: task.name }]
      : [],
  );

  if (taskLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-64" />
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
        <Skeleton className="h-64" />
      </div>
    );
  }

  if (!task) {
    return (
      <div className="flex flex-col items-center justify-center h-[50vh] gap-3 text-muted-foreground">
        <span>Task not found.</span>
        <Button variant="outline" onClick={() => navigate("/tasks")}>
          <ArrowLeft className="size-4" />
          Back to Tasks
        </Button>
      </div>
    );
  }

  const isReadOnly = task.is_archived;

  return (
    <div className="space-y-6">
      <TaskDetailHeader task={task} onDuplicate={() => setDuplicateOpen(true)} />

      <Tabs
        value={currentTab}
        onValueChange={(value) => {
          setSearchParams((prev) => {
            const next = new URLSearchParams(prev);
            if (value === "overview") {
              next.delete("tab");
            } else {
              next.set("tab", value);
            }
            return next;
          });
        }}
      >
        <TabsList>
          {tabs.map((tab) => (
            <TabsTrigger key={tab} value={tab}>
              {TAB_LABELS[tab]}
            </TabsTrigger>
          ))}
        </TabsList>

        <TabsContent value="overview" className="mt-6 space-y-6">
          <TaskStatsRow taskId={task.id} taskType={task.task_type} />

          {isQcTask && <QcDetailsCard task={task} />}
          {isEvalTask && <EvalConfigCard task={task} />}
          {!isQcTask && !isEvalTask && <DataCollectionDetailsCard task={task} />}

          {!isQcTask && <AssignmentSettingsCard taskId={task.id} taskType={task.task_type} />}

          {configHistory && configHistory.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Config History</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-2">
                  {configHistory.map((entry) => (
                    <div key={entry.id} className="flex items-start justify-between text-sm">
                      <span className="text-foreground">{entry.change_summary}</span>
                      <span className="text-muted-foreground shrink-0 ml-4 text-xs">
                        {new Date(entry.created_at).toLocaleDateString()}
                      </span>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {!isQcTask && (
          <TabsContent value="collections" className="mt-6 space-y-6">
            <TaskCollectionsTable
              taskId={task.id}
              toolbarActions={
                !isReadOnly ? (
                  <Button size="sm" variant="highlight" onClick={() => setBatchCreateOpen(true)}>
                    <Plus className="size-4" />
                    Create Collections
                  </Button>
                ) : undefined
              }
            />
            <BatchCreateDialog
              open={batchCreateOpen}
              onOpenChange={setBatchCreateOpen}
              defaultTaskId={task.id}
            />
          </TabsContent>
        )}

        {!isQcTask && (
          <TabsContent value="qc" className="mt-6 space-y-6">
            <QcTab taskId={task.id} />
          </TabsContent>
        )}

        {!isQcTask && (
          <TabsContent value="annotations" className="mt-6 space-y-6">
            <AnnotationTab taskId={task.id} />
          </TabsContent>
        )}

        {!isQcTask && (
          <TabsContent value="data" className="mt-6 space-y-6">
            <Suspense
              fallback={
                <div className="space-y-4">
                  <Skeleton className="h-24 w-full" />
                  <Skeleton className="h-64 w-full" />
                </div>
              }
            >
              <DataTab taskId={task.id} />
            </Suspense>
          </TabsContent>
        )}

        {isQcTask && (
          <TabsContent value="qc-reviewers" className="mt-6 space-y-6">
            <AssignmentConfigSection taskId={task.id} taskType={task.task_type} />
            <QcReviewersSection taskId={task.id} qcConfig={task.qc_config} />
          </TabsContent>
        )}
      </Tabs>

      <TaskWizard
        open={duplicateOpen}
        onOpenChange={setDuplicateOpen}
        initialData={{
          name: `${task.name} (copy)`,
          description: task.description ?? undefined,
          taskType: task.task_type,
          objectsList: task.objects_list ?? undefined,
          setupNotes: task.setup_notes ?? undefined,
          robotConfig: task.robot_config ? (task.robot_config as unknown as RobotConfig) : null,
          ...(isQcTask && task.qc_config ? {
            qcSourceTaskIds: task.qc_config.source_task_ids,
            qcFilter: task.qc_config.qc_filter,
          } : {}),
          ...(isEvalTask ? {
            modelId: task.model_id ?? undefined,
            evalCriteria: task.eval_criteria as { schema_version?: number; trial_timeout_secs?: number | null; custom_dimensions?: Array<{ key: string; name: string; description: string }> } ?? undefined,
          } : {}),
        }}
      />
    </div>
  );
}
