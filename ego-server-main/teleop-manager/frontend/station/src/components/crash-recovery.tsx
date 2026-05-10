/**
 * Crash recovery panel -- shown when a Dora session crashes.
 *
 * Displays error details, handles partial recording prompt (keep/discard),
 * and provides restart/dismiss actions. Rendered inside the SessionBadge
 * dropdown when session status is "crashed".
 *
 * Per locked decision: partial episodes are valid (fMP4 crash-safe encoding),
 * so "Keep" is the default/recommended action.
 */

import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { useSessionStore } from "@/stores/sessionStore";
import { useTaskStore } from "@/stores/taskStore";
import { Button } from "@/components/ui/button";
import {
  RefreshCw,
  FileText,
  X,
  CheckCircle2,
  Trash2,
} from "lucide-react";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";

export function CrashRecovery() {
  const crashError = useSessionStore((s) => s.crashError);
  const hadActiveRecording = useSessionStore((s) => s.hadActiveRecording);
  const restartSession = useSessionStore((s) => s.restartSession);
  const navigate = useSessionStore((s) => s.navigate);
  const toggleBadge = useSessionStore((s) => s.toggleBadge);

  const [partialChoice, setPartialChoice] = useState<"pending" | "kept" | "discarded">("pending");
  const [discarding, setDiscarding] = useState(false);

  // Dismiss: close badge, reset to idle
  const handleDismiss = () => {
    useSessionStore.setState({ sessionStatus: "idle", crashError: null, badgeExpanded: false });
  };

  // Keep partial episode -- just acknowledge, data is already safe on disk
  const handleKeepPartial = () => {
    setPartialChoice("kept");
  };

  // Discard partial episode -- delete the last episode
  const handleDiscardPartial = async () => {
    setDiscarding(true);
    try {
      const taskStore = useTaskStore.getState();
      const lastEpisode = taskStore.episodes?.[taskStore.episodes.length - 1];
      if (lastEpisode?.id) {
        await invoke("delete_episode", {
          episodeId: lastEpisode.id,
        });
      }
      setPartialChoice("discarded");
    } catch (error) {
      console.error("Failed to discard partial episode:", error);
      // Still mark as discarded attempt -- user can manually handle
      setPartialChoice("discarded");
    } finally {
      setDiscarding(false);
    }
  };

  // Restart session
  const handleRestart = async () => {
    toggleBadge(); // close dropdown
    await restartSession();
  };

  // View logs -- navigate to session home
  const handleViewLogs = () => {
    toggleBadge();
    navigate("dashboard");
  };

  return (
    <div className="p-3 space-y-3">
      {/* Header + error details */}
      <Alert variant="error">
        <AlertTitle>Session Crashed</AlertTitle>
        <AlertDescription>
          The Dora dataflow stopped unexpectedly.
          {crashError && (
            <p className="mt-1 font-mono break-all">{crashError}</p>
          )}
        </AlertDescription>
      </Alert>

      {/* Partial recording prompt */}
      {hadActiveRecording && partialChoice === "pending" && (
        <Alert variant="warning">
          <AlertDescription>
            <p>A recording was in progress when the crash occurred.</p>
            <div className="flex items-center gap-2 mt-2">
              <Button
                variant="outline"
                size="sm"
                onClick={handleKeepPartial}
                className="flex-1 text-[11px]"
              >
                <CheckCircle2 className="size-3" />
                Keep partial
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={handleDiscardPartial}
                disabled={discarding}
                className="flex-1 text-[11px]"
              >
                <Trash2 className="size-3" />
                {discarding ? "Discarding..." : "Discard"}
              </Button>
            </div>
            <p className="text-[10px] text-muted-foreground italic mt-2">
              Partial episodes are valid (crash-safe fMP4). Keeping is recommended.
            </p>
          </AlertDescription>
        </Alert>
      )}

      {/* Partial choice result */}
      {hadActiveRecording && partialChoice === "kept" && (
        <div className="flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400">
          <CheckCircle2 className="size-3" />
          Partial episode kept
        </div>
      )}
      {hadActiveRecording && partialChoice === "discarded" && (
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Trash2 className="size-3" />
          Partial episode discarded
        </div>
      )}

      {/* Action buttons */}
      <div className="flex items-center gap-2 pt-1 border-t border-border">
        <Button
          variant="highlight"
          size="sm"
          onClick={handleRestart}
          className="flex-1 text-[11px]"
        >
          <RefreshCw className="size-3" />
          Restart Session
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={handleViewLogs}
          className="text-[11px]"
        >
          <FileText className="size-3" />
          View Logs
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={handleDismiss}
          className="text-[11px]"
        >
          <X className="size-3" />
        </Button>
      </div>
    </div>
  );
}
