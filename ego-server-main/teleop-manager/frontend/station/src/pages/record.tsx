/**
 * Record page — wraps TaskRecordingView inside the nav shell.
 *
 * When no task is selected but a session is running, attempts to recover
 * context from the Rust backend. Otherwise shows appropriate prompts.
 */

import { useState, useEffect } from "react";
import { useTaskStore } from "@/stores/taskStore";
import { useSessionStore } from "@/stores/sessionStore";
import { TaskRecordingView } from "@/components/task-recording-view";
import { Button } from "@/components/ui/button";
import { ArrowLeft, ClipboardList, RotateCcw, Loader2 } from "lucide-react";

export function RecordPage() {
  const taskContext = useTaskStore((s) => s.taskContext);
  const restoreTaskContext = useTaskStore((s) => s.restoreTaskContext);
  const navigate = useSessionStore((s) => s.navigate);
  const goBack = useSessionStore((s) => s.goBack);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);

  // Attempt to recover task context from Rust when it's missing but session is running
  const [recovering, setRecovering] = useState(false);
  useEffect(() => {
    if (!taskContext && sessionStatus === "running" && !recovering) {
      setRecovering(true);
      restoreTaskContext().finally(() => setRecovering(false));
    }
  }, [taskContext, sessionStatus, recovering, restoreTaskContext]);

  // Show spinner while recovering context
  if (!taskContext && recovering) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-4">
        <Loader2 className="size-8 text-muted-foreground animate-spin" />
        <p className="text-muted-foreground text-sm">Restoring task context...</p>
      </div>
    );
  }

  // No task selected — show redirect prompt
  if (!taskContext) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-4">
        <ClipboardList className="size-12 text-muted-foreground" />
        <p className="text-muted-foreground text-lg font-medium">
          No task selected
        </p>
        <p className="text-muted-foreground/70 text-sm">
          Select a task from the Tasks page to start recording.
        </p>
        <div className="flex gap-3">
          <Button variant="outline" onClick={goBack}>
            <ArrowLeft className="size-4" />
            Back
          </Button>
          <Button onClick={() => navigate("tasks")}>
            Go to Tasks
          </Button>
        </div>
      </div>
    );
  }

  // Session not running — show context-appropriate message
  if (sessionStatus !== "running") {
    const isCrashed = sessionStatus === "crashed";
    return (
      <div className="flex flex-col items-center justify-center h-full gap-4">
        <p className="text-muted-foreground text-lg font-medium">
          {isCrashed ? "Session crashed" : "Session not running"}
        </p>
        <p className="text-muted-foreground/70 text-sm">
          {isCrashed
            ? "The Dora session ended unexpectedly. Restart to continue recording."
            : "Launch a session to begin recording."}
        </p>
        <div className="flex gap-3">
          <Button variant="outline" onClick={() => navigate("tasks")}>
            <ArrowLeft className="size-4" />
            Go to Tasks
          </Button>
          <Button onClick={() => navigate("session-launch")}>
            <RotateCcw className="size-4" />
            {isCrashed ? "Restart Session" : "Launch Session"}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="h-full">
      <TaskRecordingView />
    </div>
  );
}
