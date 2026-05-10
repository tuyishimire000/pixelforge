/**
 * Task setup instructions panel -- collapsible card showing objects_list,
 * setup_notes, and camera list for the current task.
 *
 * Visible at the top/left of the task recording view. Starts expanded,
 * collapses after initial review so the operator can re-expand if needed.
 */

import { useState } from "react";
import type { TaskContext } from "@/lib/tauri";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ChevronDown, ChevronRight, ClipboardList } from "lucide-react";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface SetupInstructionsProps {
  taskContext: TaskContext;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function SetupInstructions({ taskContext }: SetupInstructionsProps) {
  const [expanded, setExpanded] = useState(true);

  const hasObjects =
    taskContext.objects_list && taskContext.objects_list.length > 0;
  const hasActions =
    taskContext.expected_action_sequence && taskContext.expected_action_sequence.length > 0;
  const hasNotes =
    taskContext.setup_notes && taskContext.setup_notes.trim().length > 0;
  const hasCameras = taskContext.cameras && taskContext.cameras.length > 0;

  return (
    <Card className="py-4">
      <CardHeader className="pb-0">
        <button
          onClick={() => setExpanded((v) => !v)}
          className="flex w-full items-center gap-2 text-left"
        >
          <ClipboardList className="size-4 text-muted-foreground shrink-0" />
          <CardTitle className="text-[14px] font-sans font-semibold flex-1">
            Setup Instructions
          </CardTitle>
          {expanded ? (
            <ChevronDown className="size-4 text-muted-foreground" />
          ) : (
            <ChevronRight className="size-4 text-muted-foreground" />
          )}
        </button>
      </CardHeader>

      {expanded && (
        <CardContent className="space-y-4">
          {/* Task description */}
          <div>
            <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide mb-1">
              Task
            </p>
            <p className="text-[13px]">{taskContext.task_description}</p>
          </div>

          {/* Objects list */}
          {hasObjects && (
            <div>
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide mb-1">
                Required Objects
              </p>
              <ul className="list-disc list-inside space-y-0.5 text-[13px]">
                {taskContext.objects_list!.map((obj, i) => (
                  <li key={i}>{obj}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Expected action sequence */}
          {hasActions && (
            <div>
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide mb-1">
                Expected Steps
              </p>
              <ol className="list-decimal list-inside space-y-0.5 text-[13px]">
                {taskContext.expected_action_sequence!.map((action, i) => (
                  <li key={i}>{action}</li>
                ))}
              </ol>
            </div>
          )}

          {/* Setup notes */}
          {hasNotes && (
            <div>
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide mb-1">
                Setup Notes
              </p>
              <p className="text-[13px] whitespace-pre-wrap text-muted-foreground">
                {taskContext.setup_notes}
              </p>
            </div>
          )}

          {/* Cameras */}
          {hasCameras && (
            <div>
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide mb-1">
                Cameras
              </p>
              <div className="flex flex-wrap gap-1.5">
                {taskContext.cameras.map((cam) => (
                  <span
                    key={cam}
                    className="inline-flex items-center rounded-md bg-secondary px-2 py-0.5 text-[11px] font-mono text-secondary-foreground"
                  >
                    {cam}
                  </span>
                ))}
              </div>
            </div>
          )}
        </CardContent>
      )}
    </Card>
  );
}
