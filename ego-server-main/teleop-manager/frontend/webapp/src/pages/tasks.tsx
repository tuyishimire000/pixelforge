// Task management page with sortable list and creation wizard.

import { useState, useMemo } from "react";
import { useNavigate, Link } from "react-router-dom";
import { Plus, Archive } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/data-table/data-table";
import { createTaskColumns, buildTaskAggregates } from "@/components/tasks/task-columns";
import { TaskWizard } from "@/components/tasks/task-wizard";
import { useTasks } from "@/lib/api/tasks";
import { useCollections } from "@/lib/api/collections";
import type { Task } from "@/lib/types";

export function TasksPage() {
  const { data: tasks, isLoading } = useTasks();
  const { data: collections } = useCollections();
  const [wizardOpen, setWizardOpen] = useState(false);
  const navigate = useNavigate();

  const aggregatesMap = useMemo(
    () => buildTaskAggregates(collections ?? []),
    [collections],
  );

  const columns = useMemo(
    () => createTaskColumns(aggregatesMap),
    [aggregatesMap],
  );

  function handleRowClick(task: Task) {
    navigate(`/tasks/${task.id}`);
  }

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-serif font-bold">Tasks</h1>
          <p className="text-muted-foreground mt-1">
            Manage data collection tasks and configurations.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link to="/tasks/archived">
            <Button variant="ghost" size="sm">
              <Archive className="size-4" />
              Archived
            </Button>
          </Link>
          <Button
            variant="highlight"
            onClick={() => setWizardOpen(true)}
          >
            <Plus className="size-4" />
            Create Task
          </Button>
        </div>
      </div>

      {/* Task table */}
      <DataTable
        columns={columns}
        data={tasks ?? []}
        isLoading={isLoading}
        onRowClick={handleRowClick}
        filterColumn="name"
        filterPlaceholder="Filter tasks..."
      />

      {/* Task creation wizard */}
      <TaskWizard open={wizardOpen} onOpenChange={setWizardOpen} />
    </div>
  );
}
