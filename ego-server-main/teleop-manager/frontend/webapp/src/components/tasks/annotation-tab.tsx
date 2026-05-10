// Annotation tab for task detail: summary bar, distribute/pipeline actions,
// annotator pool, pipeline status, assignments table, inline verify/reject.

import { useState, useMemo, useEffect } from "react";
import { toast } from "sonner";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Eye,
  Loader2,
  Pencil,
  Play,
  RefreshCw,
  Send,
  Sparkles,
  Trash2,
  UserCheck,
  XCircle,
  ChevronsUpDown,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  useAnnotationAssignments,
  useUpdateAssignment,
  useDeleteAssignment,
} from "@/lib/api/annotation-assignments";
import {
  useDistributeTaskAnnotations,
  useRunTaskPipeline,
  useTaskPipelineEpisodes,
  type PipelineEpisode,
} from "@/lib/api/task-annotations";
import { useTaskAssignees } from "@/lib/api/task-assignments";
import { useRetryEnsembleRun } from "@/lib/api/ensemble-runs";
import {
  useGenerateTaskVocabulary,
  useTaskLabels,
  useTaskVocabularies,
  useUpdateVocabulary,
  useVocabularies,
  useLinkVocabularyToTask,
  useUnlinkVocabularyFromTask,
} from "@/lib/api/vocabularies";
import { AnnotatorPoolCard } from "@/components/tasks/assignment-config";
import { VocabularyEditor } from "@/components/annotations/vocabulary-editor";
import { cn } from "@/lib/utils";
import type { AnnotationAssignment, AnnotationAssignmentStatus } from "@/lib/types";
import { useRole } from "@/hooks/use-role";
import { useQueryClient } from "@tanstack/react-query";
import type { PipelineConfigOverride } from "@/lib/api/ensemble-runs";
import { resolveWristCameras } from "@/lib/wrist-camera";

// ---- Status styling ----

const STATUS_CONFIG: Record<
  AnnotationAssignmentStatus,
  { icon: typeof Eye; label: string; className: string }
> = {
  assigned: {
    icon: ClipboardList,
    label: "Assigned",
    className: "bg-blue-500/10 text-blue-600 dark:text-blue-400",
  },
  in_progress: {
    icon: Pencil,
    label: "In Progress",
    className: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  },
  submitted: {
    icon: Eye,
    label: "Submitted",
    className: "bg-purple-500/10 text-purple-600 dark:text-purple-400",
  },
  verified: {
    icon: CheckCircle2,
    label: "Verified",
    className: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  },
  rejected: {
    icon: XCircle,
    label: "Rejected",
    className: "bg-red-500/10 text-red-600 dark:text-red-400",
  },
};

const PIPELINE_STATUS_STYLE: Record<string, { label: string; className: string; icon: typeof Loader2 }> = {
  pending: { label: "Pending", className: "text-blue-600 dark:text-blue-400", icon: Loader2 },
  running: { label: "Running", className: "text-amber-600 dark:text-amber-400", icon: RefreshCw },
  completed: { label: "Completed", className: "text-emerald-600 dark:text-emerald-400", icon: CheckCircle2 },
  failed: { label: "Failed", className: "text-red-600 dark:text-red-400", icon: AlertTriangle },
};

const DEFAULT_MAX_LABELS = 16;
const MIN_MAX_LABELS = 1;
const MAX_MAX_LABELS = 50;

function normalizeMaxLabelsCap(value: string): number {
  const parsed = Number.parseInt(value, 10);
  if (Number.isNaN(parsed)) return DEFAULT_MAX_LABELS;
  return Math.min(MAX_MAX_LABELS, Math.max(MIN_MAX_LABELS, parsed));
}

// ---- Summary Bar ----

function AnnotationSummaryBar({ assignments }: { assignments: AnnotationAssignment[] }) {
  const counts = useMemo(() => {
    const c = { assigned: 0, in_progress: 0, submitted: 0, verified: 0, rejected: 0 };
    for (const a of assignments) {
      if (a.status in c) c[a.status as keyof typeof c]++;
    }
    return c;
  }, [assignments]);

  const total = assignments.length;
  const completed = counts.verified + counts.rejected;
  const completionRate = total > 0 ? ((completed / total) * 100).toFixed(1) : null;

  return (
    <div className="flex items-center gap-4 flex-wrap">
      {(Object.entries(STATUS_CONFIG) as [AnnotationAssignmentStatus, (typeof STATUS_CONFIG)[AnnotationAssignmentStatus]][]).map(
        ([status, cfg]) => {
          const Icon = cfg.icon;
          const count = counts[status] ?? 0;
          if (count === 0) return null;
          return (
            <div
              key={status}
              className={cn(
                "flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[12px] font-medium",
                cfg.className,
              )}
            >
              <Icon className="size-3.5" />
              {count} {cfg.label.toLowerCase()}
            </div>
          );
        },
      )}
      {completionRate !== null && total > 0 && (
        <div className="text-[12px] text-muted-foreground ml-auto">
          Completion: <span className="font-semibold text-foreground">{completionRate}%</span>
          <span className="text-[11px] ml-1">({completed}/{total})</span>
        </div>
      )}
    </div>
  );
}

// ---- Pipeline Status Card ----

function PipelineStatusCard({ taskId }: { taskId: string }) {
  const { data, isLoading } = useTaskPipelineEpisodes(taskId);
  const retryRun = useRetryEnsembleRun();

  const episodes = data?.episodes ?? [];

  const counts = useMemo(() => {
    const c = { no_run: 0, pending: 0, running: 0, completed: 0, failed: 0 };
    for (const ep of episodes) {
      if (!ep.pipeline_run) {
        c.no_run++;
      } else {
        const s = ep.pipeline_run.status as keyof typeof c;
        if (s in c) c[s]++;
        else c.no_run++;
      }
    }
    return c;
  }, [episodes]);

  const hasActivity = counts.pending > 0 || counts.running > 0;
  const failedEpisodes = episodes.filter((ep) => ep.pipeline_run?.status === "failed");

  if (isLoading) return <Skeleton className="h-16" />;
  if (episodes.length === 0) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-sm font-semibold flex items-center gap-2">
          <Play className="size-3.5" />
          VLM Pipeline
          {hasActivity && <Loader2 className="size-3.5 animate-spin text-muted-foreground" />}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex items-center gap-4 flex-wrap text-[12px]">
          {counts.no_run > 0 && (
            <span className="text-muted-foreground">{counts.no_run} no run</span>
          )}
          {counts.pending > 0 && (
            <span className="text-blue-600 dark:text-blue-400 font-medium">{counts.pending} pending</span>
          )}
          {counts.running > 0 && (
            <span className="text-amber-600 dark:text-amber-400 font-medium flex items-center gap-1">
              <RefreshCw className="size-3 animate-spin" />
              {counts.running} running
            </span>
          )}
          {counts.completed > 0 && (
            <span className="text-emerald-600 dark:text-emerald-400 font-medium">{counts.completed} completed</span>
          )}
          {counts.failed > 0 && (
            <span className="text-red-600 dark:text-red-400 font-medium">{counts.failed} failed</span>
          )}
          <span className="text-muted-foreground ml-auto">
            {episodes.length} total episodes
          </span>
        </div>

        {failedEpisodes.length > 0 && (
          <div className="mt-3 border-t border-border pt-3 space-y-1.5">
            <p className="text-[11px] font-medium text-red-600 dark:text-red-400">Failed runs:</p>
            {failedEpisodes.map((ep) => (
              <div key={ep.id} className="flex items-center justify-between text-[12px]">
                <span className="text-muted-foreground">
                  Episode #{ep.episode_index}
                  {ep.pipeline_run?.error_message && (
                    <span className="ml-2 text-red-500 truncate max-w-[300px] inline-block align-bottom">
                      {ep.pipeline_run.error_message}
                    </span>
                  )}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-6 text-[11px]"
                  onClick={() =>
                    retryRun.mutate(ep.id, {
                      onSuccess: () => toast.success(`Retrying episode #${ep.episode_index}`),
                      onError: (err) => toast.error(err.message),
                    })
                  }
                  disabled={retryRun.isPending}
                >
                  <RefreshCw className="size-3 mr-1" />
                  Retry
                </Button>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ---- Pipeline Modal ----

function PipelineModal({
  taskId,
  open,
  onOpenChange,
}: {
  taskId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { data, isLoading } = useTaskPipelineEpisodes(taskId, open);
  const runPipeline = useRunTaskPipeline(taskId);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [hasInitializedSelection, setHasInitializedSelection] = useState(false);
  const [includeCompleted, setIncludeCompleted] = useState(false);
  const [cameraSelectionMode, setCameraSelectionMode] = useState<"auto" | "preferred_first" | "allowlist_only">("allowlist_only");
  const [cameraAllowlist, setCameraAllowlist] = useState<string[]>([]);
  const [cameraStrict, setCameraStrict] = useState(false);
  const [geminiCameraCount, setGeminiCameraCount] = useState("1");
  const [claudeCameraCount, setClaudeCameraCount] = useState("1");
  const [gptCameraCount, setGptCameraCount] = useState("1");
  const [wristEnabled, setWristEnabled] = useState(true);
  const [wristAutoDetect, setWristAutoDetect] = useState(true);
  const [wristLeftName, setWristLeftName] = useState("");
  const [wristRightName, setWristRightName] = useState("");
  const [wristRequiredSides, setWristRequiredSides] = useState<"none" | "any" | "both">("any");
  const [factualUseWrist, setFactualUseWrist] = useState(true);

  const episodes = data?.episodes ?? [];
  useEffect(() => {
    if (!open) {
      setSelected(new Set());
      setHasInitializedSelection(false);
      return;
    }
    if (hasInitializedSelection || !data) return;

    setSelected(
      new Set(
        data.episodes
          .filter((ep) => !ep.pipeline_run)
          .map((ep) => ep.id),
      ),
    );
    setHasInitializedSelection(true);
  }, [open, data, hasInitializedSelection]);

  const cameraOptions = useMemo(() => {
    const set = new Set<string>(data?.available_cameras ?? []);
    for (const ep of episodes) {
      for (const c of ep.camera_names ?? []) set.add(c);
    }
    return Array.from(set).sort();
  }, [data?.available_cameras, episodes]);
  const allowlistSummary = useMemo(() => {
    if (cameraAllowlist.length === 0) return "Select cameras (required)";
    return cameraAllowlist
      .map((name, idx) => `${idx + 1}. ${name}`)
      .join(" | ");
  }, [cameraAllowlist]);
  const wristSuggestion = useMemo(
    () =>
      resolveWristCameras(cameraOptions, {
        leftName: wristLeftName || null,
        rightName: wristRightName || null,
        autoDetect: wristAutoDetect,
      }),
    [cameraOptions, wristLeftName, wristRightName, wristAutoDetect],
  );

  useEffect(() => {
    if (!open) return;
    if (!wristAutoDetect) return;
    if (!wristLeftName && wristSuggestion.left) setWristLeftName(wristSuggestion.left);
    if (!wristRightName && wristSuggestion.right) setWristRightName(wristSuggestion.right);
  }, [open, wristAutoDetect, wristLeftName, wristRightName, wristSuggestion.left, wristSuggestion.right]);

  // Eligible = no active run (pending/running are locked); failed can be re-run.
  // Completed requires explicit opt-in.
  const eligible = useMemo(
    () =>
      episodes.filter((ep) => {
        const status = ep.pipeline_run?.status;
        if (!status) return true;
        if (status === "failed") return true;
        if (status === "completed") return includeCompleted;
        return false;
      }),
    [episodes, includeCompleted],
  );

  const allEligibleSelected = eligible.length > 0 && eligible.every((ep) => selected.has(ep.id));

  function toggleAll() {
    if (allEligibleSelected) {
      setSelected(new Set());
    } else {
      setSelected(new Set(eligible.map((ep) => ep.id)));
    }
  }

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function handleRun() {
    const ids = Array.from(selected);
    if (cameraSelectionMode === "allowlist_only" && cameraAllowlist.length === 0) {
      toast.error("Select at least one camera in the allowlist.");
      return;
    }
    const parseCount = (value: string, fallback: number) => {
      const parsed = parseInt(value, 10);
      if (Number.isNaN(parsed)) return fallback;
      return Math.max(1, Math.min(4, parsed));
    };
    const config: PipelineConfigOverride = {
      camera_selection_mode: cameraSelectionMode,
      camera_allowlist: cameraAllowlist,
      camera_preferred_order: cameraAllowlist,
      camera_strict: cameraStrict,
      wrist_camera_enabled: wristEnabled,
      wrist_camera_auto_detect: wristAutoDetect,
      wrist_camera_left_name: wristLeftName || null,
      wrist_camera_right_name: wristRightName || null,
      wrist_camera_required_sides: wristRequiredSides,
      narration_factual_review_use_wrist_cameras: factualUseWrist,
      adapter_camera_count: {
        gemini: parseCount(geminiCameraCount, 1),
        claude: parseCount(claudeCameraCount, 1),
        gpt: parseCount(gptCameraCount, 1),
      },
    };
    runPipeline.mutate(
      ids.length > 0 ? { episode_ids: ids, config } : undefined,
      {
        onSuccess: (data) => {
          if (data.triggered === 0) {
            toast.info(data.message ?? "No episodes eligible for pipeline");
          } else {
            toast.success(`Triggered pipeline for ${data.triggered} episodes`);
          }
          setSelected(new Set());
          setIncludeCompleted(false);
          setCameraSelectionMode("allowlist_only");
          setCameraAllowlist([]);
          setCameraStrict(false);
          setGeminiCameraCount("1");
          setClaudeCameraCount("1");
          setGptCameraCount("1");
          setWristEnabled(true);
          setWristAutoDetect(true);
          setWristLeftName("");
          setWristRightName("");
          setWristRequiredSides("any");
          setFactualUseWrist(true);
          onOpenChange(false);
        },
        onError: (err) => toast.error(`Pipeline failed: ${err.message}`),
      },
    );
  }

  function statusBadge(ep: PipelineEpisode) {
    if (!ep.pipeline_run) {
      return <span className="text-[11px] text-muted-foreground">No run</span>;
    }
    const cfg = PIPELINE_STATUS_STYLE[ep.pipeline_run.status];
    if (!cfg) return <span className="text-[11px]">{ep.pipeline_run.status}</span>;
    const Icon = cfg.icon;
    return (
      <span className={cn("text-[11px] font-medium inline-flex items-center gap-1", cfg.className)}>
        <Icon className={cn("size-3", ep.pipeline_run.status === "running" && "animate-spin")} />
        {cfg.label}
      </span>
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[80vh]">
        <DialogHeader>
          <DialogTitle>Run VLM Pipeline</DialogTitle>
          <DialogDescription>
            Select which QC-approved episodes to run the ensemble annotation pipeline on.
            Episodes with active runs (pending/running) cannot be re-selected.
            Completed runs require an explicit opt-in to re-run.
          </DialogDescription>
        </DialogHeader>

        <div className="flex-1 overflow-y-auto min-h-0">
          {isLoading ? (
            <div className="space-y-2 py-4">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : episodes.length === 0 ? (
            <div className="py-8 text-center text-[13px] text-muted-foreground">
              No QC-approved episodes found for this task.
            </div>
          ) : (
            <div className="space-y-3">
              <div className="rounded-md border border-border p-3 space-y-3">
                <div className="text-[12px] font-medium">Camera Selection</div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Mode</label>
                    <Select
                      value={cameraSelectionMode}
                      onValueChange={(v) =>
                        setCameraSelectionMode(v as "auto" | "preferred_first" | "allowlist_only")
                      }
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="auto">Auto (heuristic)</SelectItem>
                        <SelectItem value="preferred_first">Use Allowlist First</SelectItem>
                        <SelectItem value="allowlist_only">Allowlist Only</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Strict Camera Match</label>
                    <div className="h-10 flex items-center px-3 rounded-md border border-input">
                      <Checkbox
                        id="camera-strict"
                        checked={cameraStrict}
                        onCheckedChange={(checked) => setCameraStrict(Boolean(checked))}
                      />
                      <label htmlFor="camera-strict" className="ml-2 text-[12px] cursor-pointer">
                        Fail if preferred/allowlist cameras are unavailable
                      </label>
                    </div>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Ordered Allowlist</label>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="outline"
                          className="h-10 w-full justify-between border-input bg-background px-3 py-2 text-sm font-normal"
                        >
                          <span className="truncate">
                            {allowlistSummary}
                          </span>
                          <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-64">
                        <DropdownMenuLabel>Cameras From Episodes</DropdownMenuLabel>
                        <DropdownMenuSeparator />
                        {cameraOptions.length === 0 ? (
                          <div className="px-2.5 py-2 text-[12px] text-muted-foreground">No camera names available</div>
                        ) : (
                          cameraOptions.map((cameraName) => (
                            <DropdownMenuCheckboxItem
                              key={cameraName}
                              onSelect={(event) => event.preventDefault()}
                              checked={cameraAllowlist.includes(cameraName)}
                              onCheckedChange={(checked) => {
                                setCameraAllowlist((prev) => {
                                  if (checked === true) {
                                    if (prev.includes(cameraName)) return prev;
                                    return [...prev, cameraName];
                                  }
                                  return prev.filter((name) => name !== cameraName);
                                });
                              }}
                            >
                              {cameraAllowlist.includes(cameraName)
                                ? `${cameraAllowlist.indexOf(cameraName) + 1}. ${cameraName}`
                                : cameraName}
                            </DropdownMenuCheckboxItem>
                          ))
                        )}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Gemini Camera Count</label>
                    <Select value={geminiCameraCount} onValueChange={setGeminiCameraCount}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="1">1</SelectItem>
                        <SelectItem value="2">2</SelectItem>
                        <SelectItem value="3">3</SelectItem>
                        <SelectItem value="4">4</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Claude Camera Count</label>
                    <Select value={claudeCameraCount} onValueChange={setClaudeCameraCount}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="1">1</SelectItem>
                        <SelectItem value="2">2</SelectItem>
                        <SelectItem value="3">3</SelectItem>
                        <SelectItem value="4">4</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">GPT Adapter Camera Count</label>
                    <Select value={gptCameraCount} onValueChange={setGptCameraCount}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="1">1</SelectItem>
                        <SelectItem value="2">2</SelectItem>
                        <SelectItem value="3">3</SelectItem>
                        <SelectItem value="4">4</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Wrist Cameras Enabled</label>
                    <div className="h-10 flex items-center px-3 rounded-md border border-input">
                      <Checkbox
                        id="wrist-enabled"
                        checked={wristEnabled}
                        onCheckedChange={(checked) => setWristEnabled(Boolean(checked))}
                      />
                      <label htmlFor="wrist-enabled" className="ml-2 text-[12px] cursor-pointer">
                        Enable wrist camera context
                      </label>
                    </div>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Wrist Auto-Detect</label>
                    <div className="h-10 flex items-center px-3 rounded-md border border-input">
                      <Checkbox
                        id="wrist-auto-detect"
                        checked={wristAutoDetect}
                        onCheckedChange={(checked) => setWristAutoDetect(Boolean(checked))}
                      />
                      <label htmlFor="wrist-auto-detect" className="ml-2 text-[12px] cursor-pointer">
                        Fill left/right from camera names
                      </label>
                    </div>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Use In Factual Review</label>
                    <div className="h-10 flex items-center px-3 rounded-md border border-input">
                      <Checkbox
                        id="factual-use-wrist"
                        checked={factualUseWrist}
                        onCheckedChange={(checked) => setFactualUseWrist(Boolean(checked))}
                      />
                      <label htmlFor="factual-use-wrist" className="ml-2 text-[12px] cursor-pointer">
                        Apply wrist context in Layer 3
                      </label>
                    </div>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Left Wrist Camera</label>
                    <Select value={wristLeftName || "__none__"} onValueChange={(v) => setWristLeftName(v === "__none__" ? "" : v)}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="__none__">None</SelectItem>
                        {cameraOptions.map((cameraName) => (
                          <SelectItem key={`wrist-left-${cameraName}`} value={cameraName}>
                            {cameraName}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Right Wrist Camera</label>
                    <Select value={wristRightName || "__none__"} onValueChange={(v) => setWristRightName(v === "__none__" ? "" : v)}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="__none__">None</SelectItem>
                        {cameraOptions.map((cameraName) => (
                          <SelectItem key={`wrist-right-${cameraName}`} value={cameraName}>
                            {cameraName}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-muted-foreground">Wrist Required Sides</label>
                    <Select
                      value={wristRequiredSides}
                      onValueChange={(v) => setWristRequiredSides(v as "none" | "any" | "both")}
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="none">None Required</SelectItem>
                        <SelectItem value="any">Any Side</SelectItem>
                        <SelectItem value="both">Both Sides</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>
                {(wristSuggestion.left || wristSuggestion.right) && (
                  <div className="flex flex-wrap gap-1.5">
                    {wristSuggestion.left && (
                      <Badge variant="chip" className="text-[10px]">
                        Suggested left: {wristSuggestion.left}
                      </Badge>
                    )}
                    {wristSuggestion.right && (
                      <Badge variant="chip" className="text-[10px]">
                        Suggested right: {wristSuggestion.right}
                      </Badge>
                    )}
                  </div>
                )}
                {cameraAllowlist.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {cameraAllowlist.map((cameraName, index) => (
                      <Badge key={`allow-${cameraName}`} variant="chip" className="text-[10px]">
                        {index + 1}. {cameraName}
                      </Badge>
                    ))}
                  </div>
                )}
              </div>

              <div className="rounded-md border border-border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="w-10">
                        <Checkbox
                          checked={allEligibleSelected}
                          onCheckedChange={toggleAll}
                          disabled={eligible.length === 0}
                        />
                      </TableHead>
                      <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">Episode</TableHead>
                      <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">Collection</TableHead>
                      <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">Pipeline Status</TableHead>
                      <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em] text-right">Cost</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {episodes.map((ep) => {
                      const status = ep.pipeline_run?.status;
                      const isEligible =
                        !status ||
                        status === "failed" ||
                        (status === "completed" && includeCompleted);
                      const isChecked = selected.has(ep.id);
                      return (
                        <TableRow
                          key={ep.id}
                          className={cn(
                            isEligible && "cursor-pointer hover:bg-muted/50",
                            !isEligible && "opacity-60",
                          )}
                          onClick={() => isEligible && toggle(ep.id)}
                        >
                          <TableCell onClick={(e) => e.stopPropagation()}>
                            <Checkbox
                              checked={isChecked}
                              onCheckedChange={() => toggle(ep.id)}
                              disabled={!isEligible}
                            />
                          </TableCell>
                          <TableCell className="font-mono text-[13px]">
                            #{ep.episode_index}
                          </TableCell>
                          <TableCell className="text-[13px] text-muted-foreground">
                            {ep.collection_name ?? "—"}
                          </TableCell>
                          <TableCell>
                            {statusBadge(ep)}
                          </TableCell>
                          <TableCell className="text-right text-[12px] text-muted-foreground">
                            {ep.pipeline_run?.total_cost != null
                              ? `$${ep.pipeline_run.total_cost.toFixed(4)}`
                              : "—"}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            </div>
          )}
        </div>

        <DialogFooter>
          <div className="flex items-center gap-2 w-full justify-between">
            <div className="flex items-center gap-4 text-[12px] text-muted-foreground">
              <span>
                {selected.size} of {eligible.length} eligible selected
              </span>
              <div className="flex items-center gap-2">
                <Checkbox
                  id="include-completed-runs"
                  checked={includeCompleted}
                  onCheckedChange={(checked) => {
                    const next = Boolean(checked);
                    setIncludeCompleted(next);
                    if (!next) {
                      setSelected((prev) => {
                        const filtered = new Set(
                          Array.from(prev).filter((id) => {
                            const ep = episodes.find((e) => e.id === id);
                            return ep?.pipeline_run?.status !== "completed";
                          }),
                        );
                        return filtered;
                      });
                    }
                  }}
                />
                <label htmlFor="include-completed-runs" className="cursor-pointer select-none">
                  Include completed runs (re-run)
                </label>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Button variant="outline" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button
                variant="highlight"
                onClick={handleRun}
                disabled={
                  selected.size === 0 ||
                  runPipeline.isPending ||
                  (cameraSelectionMode === "allowlist_only" && cameraAllowlist.length === 0)
                }
              >
                {runPipeline.isPending ? (
                  <Loader2 className="size-4 mr-1.5 animate-spin" />
                ) : (
                  <Play className="size-4 mr-1.5" />
                )}
                {runPipeline.isPending
                  ? "Running..."
                  : `Run Pipeline (${selected.size})`}
              </Button>
            </div>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ---- Assignments Table ----

type AnnotationFilter = "all" | AnnotationAssignmentStatus;

function AnnotationAssignmentsTable({
  assignments,
  filter,
  onFilterChange,
}: {
  assignments: AnnotationAssignment[];
  filter: AnnotationFilter;
  onFilterChange: (f: AnnotationFilter) => void;
}) {
  const updateAssignment = useUpdateAssignment();
  const deleteAssignment = useDeleteAssignment();

  const filtered = useMemo(() => {
    if (filter === "all") return assignments;
    return assignments.filter((a) => a.status === filter);
  }, [assignments, filter]);

  function handleVerify(id: string) {
    updateAssignment.mutate(
      { id, status: "verified" },
      {
        onSuccess: () => toast.success("Assignment verified"),
        onError: (err) => toast.error(`Failed: ${err.message}`),
      },
    );
  }

  function handleReject(id: string) {
    updateAssignment.mutate(
      { id, status: "rejected" },
      {
        onSuccess: () => toast.success("Assignment rejected"),
        onError: (err) => toast.error(`Failed: ${err.message}`),
      },
    );
  }

  function handleUnassign(id: string) {
    deleteAssignment.mutate(id, {
      onSuccess: () => toast.success("Assignment removed"),
      onError: (err) => toast.error(`Failed: ${err.message}`),
    });
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <Select value={filter} onValueChange={(v) => onFilterChange(v as AnnotationFilter)}>
          <SelectTrigger className="w-[160px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All</SelectItem>
            <SelectItem value="assigned">Assigned</SelectItem>
            <SelectItem value="in_progress">In Progress</SelectItem>
            <SelectItem value="submitted">Submitted</SelectItem>
            <SelectItem value="verified">Verified</SelectItem>
            <SelectItem value="rejected">Rejected</SelectItem>
          </SelectContent>
        </Select>
        <span className="text-[12px] text-muted-foreground">{filtered.length} assignments</span>
      </div>

      {filtered.length === 0 ? (
        <div className="bg-card/50 border border-border rounded-xl p-6 text-center">
          <ClipboardList className="size-6 text-muted-foreground/40 mx-auto mb-1.5" />
          <p className="text-[13px] text-muted-foreground">No annotation assignments match this filter.</p>
        </div>
      ) : (
        <div className="rounded-md border border-border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">Episode</TableHead>
                <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">Annotator</TableHead>
                <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em]">Status</TableHead>
                <TableHead className="text-[10px] font-semibold uppercase tracking-[0.14em] text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {filtered.map((a) => {
                const cfg = STATUS_CONFIG[a.status];
                const Icon = cfg?.icon ?? Eye;
                return (
                  <TableRow key={a.id}>
                    <TableCell className="font-mono text-[13px]">
                      #{a.episode_index ?? "?"}
                    </TableCell>
                    <TableCell className="text-[13px]">
                      {a.annotator_name ?? a.annotator_id.slice(0, 8)}
                    </TableCell>
                    <TableCell>
                      <span
                        className={cn(
                          "text-[11px] font-medium px-2 py-0.5 rounded-full inline-flex items-center gap-1",
                          cfg?.className ?? "",
                        )}
                      >
                        <Icon className="size-3" />
                        {cfg?.label ?? a.status}
                      </span>
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex items-center justify-end gap-1">
                        {a.status === "submitted" && (
                          <>
                            <Button
                              variant="ghost"
                              size="sm"
                              className="h-7 text-emerald-600 hover:text-emerald-700"
                              onClick={() => handleVerify(a.id)}
                              disabled={updateAssignment.isPending}
                            >
                              <UserCheck className="size-3.5 mr-1" />
                              Verify
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              className="h-7 text-red-600 hover:text-red-700"
                              onClick={() => handleReject(a.id)}
                              disabled={updateAssignment.isPending}
                            >
                              <XCircle className="size-3.5 mr-1" />
                              Reject
                            </Button>
                          </>
                        )}
                        {a.status === "assigned" && (
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 text-muted-foreground hover:text-destructive"
                            onClick={() => handleUnassign(a.id)}
                            disabled={deleteAssignment.isPending}
                          >
                            <Trash2 className="size-3.5 mr-1" />
                            Unassign
                          </Button>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}

// ---- Main Annotation Tab ----

export function AnnotationTab({ taskId }: { taskId: string }) {
  const [filter, setFilter] = useState<AnnotationFilter>("all");
  const [pipelineModalOpen, setPipelineModalOpen] = useState(false);
  const [vocabModalOpen, setVocabModalOpen] = useState(false);
  const [selectedExistingVocabId, setSelectedExistingVocabId] = useState<string>("");
  const [switchVocabId, setSwitchVocabId] = useState<string>("");
  const [maxLabelsCap, setMaxLabelsCap] = useState<string>(String(DEFAULT_MAX_LABELS));

  const { data: assignments, isLoading: assignmentsLoading } =
    useAnnotationAssignments({ task_id: taskId });
  const { data: vocabLabels, isLoading: vocabLoading } = useTaskLabels(taskId);
  const { data: taskVocabularies } = useTaskVocabularies(taskId);
  const { data: existingVocabularies, isLoading: existingVocabLoading } = useVocabularies(false);
  const generateVocabulary = useGenerateTaskVocabulary();
  const linkVocabulary = useLinkVocabularyToTask();
  const unlinkVocabulary = useUnlinkVocabularyFromTask();
  const updateVocabulary = useUpdateVocabulary();
  const { data: assigneeData, isLoading: assigneesLoading } =
    useTaskAssignees(taskId);
  const distribute = useDistributeTaskAnnotations(taskId);
  const { isManagerOrAdmin } = useRole();
  const queryClient = useQueryClient();

  const assignees = assigneeData?.assignees ?? [];
  const allAssignments = assignments ?? [];
  const hasVocabulary = (vocabLabels?.length ?? 0) > 0;
  const actionsDisabled = !hasVocabulary;
  const primaryVocabulary = taskVocabularies?.[0]?.vocabulary ?? null;
  const vocabLabelCount = primaryVocabulary?.labels?.length ?? 0;
  const vocabGroupCount = primaryVocabulary?.groups?.length ?? 0;
  const selectableVocabularies = (existingVocabularies ?? []).filter((v) => !v.is_archived);
  const switchableVocabularies = selectableVocabularies.filter(
    (vocab) => vocab.id !== primaryVocabulary?.id,
  );

  function handleMaxLabelsCapInput(value: string) {
    const digitsOnly = value.replace(/[^\d]/g, "");
    setMaxLabelsCap(digitsOnly);
  }

  function handleMaxLabelsCapBlur() {
    setMaxLabelsCap(String(normalizeMaxLabelsCap(maxLabelsCap)));
  }

  function handleGenerateVocabulary() {
    const maxLabels = normalizeMaxLabelsCap(maxLabelsCap);
    generateVocabulary.mutate(
      { taskId, maxLabels },
      {
        onSuccess: () => toast.success("Vocabulary generated"),
        onError: (err) => toast.error(err.message),
      },
    );
  }

  function handleLinkVocabulary() {
    if (!selectedExistingVocabId) return;
    linkVocabulary.mutate(
      { taskId, vocabularyId: selectedExistingVocabId },
      {
        onSuccess: () => {
          toast.success("Vocabulary linked to task");
          setSelectedExistingVocabId("");
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }

  async function handleSwitchVocabulary() {
    if (!switchVocabId || !taskVocabularies || taskVocabularies.length === 0) return;
    try {
      for (const tv of taskVocabularies) {
        await unlinkVocabulary.mutateAsync({ taskId, vocabularyId: tv.vocabulary_id });
      }
      await linkVocabulary.mutateAsync({ taskId, vocabularyId: switchVocabId });
      toast.success("Vocabulary switched");
      setSwitchVocabId("");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to switch vocabulary";
      toast.error(message);
    }
  }

  async function handleRegenerateVocabulary() {
    const maxLabels = normalizeMaxLabelsCap(maxLabelsCap);
    try {
      await generateVocabulary.mutateAsync({ taskId, maxLabels });
      toast.success("Vocabulary regenerated");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to regenerate vocabulary";
      toast.error(message);
    }
  }
  function handleSaveVocabulary(data: {
    name: string;
    description: string | null;
    labels: Array<{ id: string; name: string; group: string | null; color: string | null; description: string | null; order: number }>;
    groups: Array<{ id: string; name: string; order: number }>;
  }) {
    if (!primaryVocabulary) return;
    updateVocabulary.mutate(
      {
        id: primaryVocabulary.id,
        name: data.name,
        description: data.description,
        labels: data.labels,
        groups: data.groups,
      },
      {
        onSuccess: () => {
          queryClient.invalidateQueries({ queryKey: ["vocabularies", "task", taskId, "labels"] });
          queryClient.invalidateQueries({ queryKey: ["vocabularies", "task", taskId] });
          toast.success("Vocabulary updated");
          setVocabModalOpen(false);
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }

  function handleDistribute() {
    distribute.mutate(undefined, {
      onSuccess: (data) => {
        if (data.total_distributed === 0) {
          toast.info(data.message ?? "No episodes to distribute");
        } else {
          toast.success(`Distributed ${data.total_distributed} annotation assignments`);
        }
      },
      onError: (err) => toast.error(`Distribution failed: ${err.message}`),
    });
  }

  return (
    <div className="space-y-6">
      {!vocabLoading && !hasVocabulary && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-semibold flex items-center gap-2">
              Action Vocabulary Required
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-[13px] text-muted-foreground">
              An action vocabulary is required before annotations can be distributed or the
              VLM pipeline can run. This will auto-generate labels from the task info using OpenAI.
            </p>
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="space-y-3">
                <div className="space-y-1 w-[120px]">
                  <label className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    Max Labels
                  </label>
                  <Input
                    type="number"
                    inputMode="numeric"
                    min={MIN_MAX_LABELS}
                    max={MAX_MAX_LABELS}
                    step={1}
                    value={maxLabelsCap}
                    onChange={(event) => handleMaxLabelsCapInput(event.target.value)}
                    onBlur={handleMaxLabelsCapBlur}
                    disabled={generateVocabulary.isPending}
                    className="h-9 text-[13px]"
                  />
                </div>
                <p className="text-[12px] text-muted-foreground">
                  Uses standard manipulation primitives (grasp, transport, place, etc.)
                  paired with your task objects.
                </p>
                <Button
                  variant="highlight"
                  onClick={handleGenerateVocabulary}
                  disabled={!isManagerOrAdmin || generateVocabulary.isPending}
                >
                  {generateVocabulary.isPending ? (
                    <Loader2 className="size-4 mr-1.5 animate-spin" />
                  ) : (
                    <Sparkles className="size-4 mr-1.5" />
                  )}
                  {generateVocabulary.isPending ? "Generating..." : "Generate Vocabulary"}
                </Button>
              </div>

              <div className="space-y-3">
                <div className="space-y-1 max-w-md">
                  <label className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    Choose Existing Vocabulary
                  </label>
                  <Select
                    value={selectedExistingVocabId}
                    onValueChange={setSelectedExistingVocabId}
                    disabled={existingVocabLoading || selectableVocabularies.length === 0}
                  >
                    <SelectTrigger className="h-9 text-[13px] max-w-md">
                      <SelectValue placeholder={
                        existingVocabLoading
                          ? "Loading vocabularies..."
                          : selectableVocabularies.length === 0
                            ? "No vocabularies available"
                            : "Select a vocabulary"
                      } />
                    </SelectTrigger>
                    <SelectContent>
                      {selectableVocabularies.map((vocab) => (
                        <SelectItem key={vocab.id} value={vocab.id}>
                          {vocab.name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <Button
                  variant="outline"
                  onClick={handleLinkVocabulary}
                  disabled={!isManagerOrAdmin || !selectedExistingVocabId || linkVocabulary.isPending}
                >
                  {linkVocabulary.isPending ? (
                    <Loader2 className="size-4 mr-1.5 animate-spin" />
                  ) : null}
                  {linkVocabulary.isPending ? "Linking..." : "Link Vocabulary"}
                </Button>
              </div>
            </div>

            {!isManagerOrAdmin && (
              <span className="text-[12px] text-muted-foreground">
                Ask a manager or admin to generate or link the required vocabulary.
              </span>
            )}
          </CardContent>
        </Card>
      )}

      {hasVocabulary && primaryVocabulary && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-semibold">Action Vocabulary</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between gap-3 flex-wrap">
              <div>
                <p className="text-[13px] font-medium text-foreground">
                  {primaryVocabulary.name}
                </p>
                <p className="text-[12px] text-muted-foreground">
                  {vocabLabelCount} labels · {vocabGroupCount} groups · v{primaryVocabulary.version}
                </p>
              </div>
              <Button
                variant="outline"
                onClick={() => setVocabModalOpen(true)}
                disabled={!isManagerOrAdmin}
              >
                Edit Vocabulary
              </Button>
            </div>

            <div className="grid gap-3 sm:grid-cols-[1fr_auto]">
              <div className="space-y-1 max-w-md">
                <label className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                  Switch to Existing Vocabulary
                </label>
                <Select
                  value={switchVocabId}
                  onValueChange={setSwitchVocabId}
                  disabled={existingVocabLoading || switchableVocabularies.length === 0}
                >
                  <SelectTrigger className="h-9 text-[13px] max-w-md">
                    <SelectValue placeholder={
                      existingVocabLoading
                        ? "Loading vocabularies..."
                        : switchableVocabularies.length === 0
                          ? "No other vocabularies available"
                          : "Select a vocabulary"
                    } />
                  </SelectTrigger>
                  <SelectContent>
                    {switchableVocabularies.map((vocab) => (
                      <SelectItem key={vocab.id} value={vocab.id}>
                        {vocab.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="flex items-end">
                <Button
                  variant="outline"
                  onClick={handleSwitchVocabulary}
                  disabled={
                    !isManagerOrAdmin ||
                    !switchVocabId ||
                    unlinkVocabulary.isPending ||
                    linkVocabulary.isPending
                  }
                >
                  {(unlinkVocabulary.isPending || linkVocabulary.isPending) && (
                    <Loader2 className="size-4 mr-1.5 animate-spin" />
                  )}
                  Switch
                </Button>
              </div>
            </div>

            <div className="flex items-center justify-between gap-3 flex-wrap">
              <p className="text-[12px] text-muted-foreground">
                Regenerate replaces the current vocabulary using the task info and targets above.
              </p>
              <div className="flex items-end gap-2">
                <div className="space-y-1 w-[120px]">
                  <label className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    Max Labels
                  </label>
                  <Input
                    type="number"
                    inputMode="numeric"
                    min={MIN_MAX_LABELS}
                    max={MAX_MAX_LABELS}
                    step={1}
                    value={maxLabelsCap}
                    onChange={(event) => handleMaxLabelsCapInput(event.target.value)}
                    onBlur={handleMaxLabelsCapBlur}
                    disabled={generateVocabulary.isPending}
                    className="h-9 text-[13px]"
                  />
                </div>
                <Button
                  variant="outline"
                  onClick={handleRegenerateVocabulary}
                  disabled={
                    !isManagerOrAdmin ||
                    generateVocabulary.isPending
                  }
                >
                  {generateVocabulary.isPending && (
                    <Loader2 className="size-4 mr-1.5 animate-spin" />
                  )}
                  Regenerate Vocabulary
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Summary bar */}
      {assignmentsLoading ? (
        <Skeleton className="h-10" />
      ) : (
        <AnnotationSummaryBar assignments={allAssignments} />
      )}

      {/* Actions */}
      <div className="flex items-center gap-3">
        <Button
          variant="highlight"
          onClick={handleDistribute}
          disabled={distribute.isPending || assignees.length === 0 || actionsDisabled}
        >
          {distribute.isPending ? (
            <Loader2 className="size-4 mr-1.5 animate-spin" />
          ) : (
            <Send className="size-4 mr-1.5" />
          )}
          {distribute.isPending ? "Distributing..." : "Distribute Annotations"}
        </Button>
        <Button
          variant="outline"
          onClick={() => setPipelineModalOpen(true)}
          disabled={actionsDisabled}
        >
          <Play className="size-4 mr-1.5" />
          Run Pipeline
        </Button>
        {assignees.length === 0 && !actionsDisabled && (
          <p className="text-[12px] text-muted-foreground">
            Add annotators below to enable distribution
          </p>
        )}
        {actionsDisabled && (
          <p className="text-[12px] text-muted-foreground">
            Generate a task vocabulary to enable annotation actions
          </p>
        )}
      </div>

      {/* Pipeline status */}
      <PipelineStatusCard taskId={taskId} />

      {/* Annotator pool */}
      {assigneesLoading ? (
        <Skeleton className="h-20" />
      ) : (
        <AnnotatorPoolCard taskId={taskId} taskType="data_collection" />
      )}

      {/* Assignments table */}
      {assignmentsLoading ? (
        <Skeleton className="h-64" />
      ) : (
        <AnnotationAssignmentsTable
          assignments={allAssignments}
          filter={filter}
          onFilterChange={setFilter}
        />
      )}

      {/* Pipeline modal */}
      <PipelineModal
        taskId={taskId}
        open={pipelineModalOpen}
        onOpenChange={setPipelineModalOpen}
      />

      <Dialog open={vocabModalOpen} onOpenChange={setVocabModalOpen}>
        <DialogContent className="max-w-3xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Edit Vocabulary</DialogTitle>
            <DialogDescription>
              Update labels and groups for this task. Changes take effect immediately for annotation.
            </DialogDescription>
          </DialogHeader>
          {primaryVocabulary && (
            <VocabularyEditor
              initialData={{
                name: primaryVocabulary.name,
                description: primaryVocabulary.description,
                labels: primaryVocabulary.labels ?? [],
                groups: primaryVocabulary.groups ?? [],
              }}
              onSave={handleSaveVocabulary}
              onCancel={() => setVocabModalOpen(false)}
              isLoading={updateVocabulary.isPending}
            />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
