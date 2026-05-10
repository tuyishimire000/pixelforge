// Multi-step task creation wizard dialog.
// Branches by task type: data_collection/dagger, qc_review, model_eval.

import { useState, useEffect, useMemo } from "react";
import { toast } from "sonner";
import { Loader2, Plus, X, Check, Search } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Checkbox } from "@/components/ui/checkbox";
import { Separator } from "@/components/ui/separator";
import { RobotConfigStep } from "./robot-config-step";
import { useCreateTask, useTasks, useSetTaskReviewers, type TaskCreatePayload } from "@/lib/api/tasks";
import { useBatchCreateCollections, useUsers } from "@/lib/api/collections";
import { useModels } from "@/lib/api/models";
import {
  ROBOT_TYPE_LABELS,
  ARM_PLATFORM_LABELS,
  TRAINING_TARGET_LABELS,
  type RobotConfig,
} from "@/lib/robot-config";
import { cn } from "@/lib/utils";
import type { User as UserType } from "@/lib/types";

const STEPS = [
  "Name & Description",
  "Objects & Setup",
  "Robot Config",
  "Collections",
  "Review & Create",
] as const;

const QC_STEPS = [
  "Name & Description",
  "Source Tasks",
  "Reviewers",
  "Review & Create",
] as const;

const EVAL_STEPS = [
  "Name & Description",
  "Model & Eval Config",
  "Robot Config",
  "Collections",
  "Review & Create",
] as const;

const TASK_TYPES = [
  { value: "data_collection", label: "Data Collection" },
  { value: "model_eval", label: "Model Eval" },
  { value: "dagger", label: "DAgger" },
  { value: "qc_review", label: "QC Review" },
] as const;

interface EvalDimension {
  key: string;
  name: string;
  description: string;
}

interface TaskWizardProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialData?: {
    name?: string;
    description?: string;
    taskType?: string;
    objectsList?: string[];
    expectedActions?: string[];
    setupNotes?: string;
    robotConfig?: RobotConfig | null;
    qcSourceTaskIds?: string[];
    qcFilter?: "unreviewed" | "flagged_only" | "all";
    modelId?: string | null;
    evalCriteria?: {
      schema_version?: number;
      trial_timeout_secs?: number | null;
      custom_dimensions?: EvalDimension[];
    } | null;
  };
}

function StepIndicator({ current, total }: { current: number; total: number }) {
  return (
    <div className="flex items-center gap-0 w-full mb-6">
      {Array.from({ length: total }).map((_, i) => (
        <div key={i} className="flex items-center flex-1 last:flex-none">
          {/* Circle */}
          <div
            className={cn(
              "size-7 rounded-full flex items-center justify-center text-xs font-semibold shrink-0 transition-colors",
              i < current
                ? "bg-highlight text-highlight-foreground"
                : i === current
                  ? "bg-highlight text-highlight-foreground"
                  : "bg-surface text-muted-foreground"
            )}
          >
            {i < current ? <Check className="size-3.5" /> : i + 1}
          </div>
          {/* Connector line */}
          {i < total - 1 && (
            <div
              className={cn(
                "h-px flex-1 mx-2 transition-colors",
                i < current ? "bg-highlight" : "bg-border"
              )}
            />
          )}
        </div>
      ))}
    </div>
  );
}

export function TaskWizard({ open, onOpenChange, initialData }: TaskWizardProps) {
  const createTask = useCreateTask();
  const setTaskReviewers = useSetTaskReviewers();
  const batchCreateCollections = useBatchCreateCollections();
  const [step, setStep] = useState(0);

  // Form data — shared
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [taskType, setTaskType] = useState("data_collection");
  const [setupNotes, setSetupNotes] = useState("");

  // Form data — data_collection / dagger
  const [objectsList, setObjectsList] = useState<string[]>([]);
  const [objectInput, setObjectInput] = useState("");
  const [expectedActions, setExpectedActions] = useState<string[]>([]);
  const [actionInput, setActionInput] = useState("");
  const [robotConfig, setRobotConfig] = useState<RobotConfig | null>(null);

  // Form data — qc_review
  const [qcSourceTaskIds, setQcSourceTaskIds] = useState<string[]>([]);
  const [qcFilter, setQcFilter] = useState<"unreviewed" | "flagged_only" | "all">("unreviewed");
  const [qcReviewerIds, setQcReviewerIds] = useState<Set<string>>(new Set());

  // Form data — model_eval
  const [modelId, setModelId] = useState<string | null>(null);
  const [trialTimeoutSecs, setTrialTimeoutSecs] = useState("");
  const [customDimensions, setCustomDimensions] = useState<EvalDimension[]>([]);
  const [dimKeyInput, setDimKeyInput] = useState("");
  const [dimNameInput, setDimNameInput] = useState("");
  const [dimDescInput, setDimDescInput] = useState("");

  // Form data — collections (optional, for data_collection / dagger / model_eval)
  const [colTargetEpisodes, setColTargetEpisodes] = useState("");
  const [colPriority, setColPriority] = useState("0");
  const [colDueDate, setColDueDate] = useState("");
  const [colSelectedOperatorIds, setColSelectedOperatorIds] = useState<Set<string>>(new Set());
  const [colOperatorQuery, setColOperatorQuery] = useState("");

  // Queries
  const { data: allTasks } = useTasks();
  const { data: allUsers } = useUsers();
  const { data: allModels } = useModels();

  const isQc = taskType === "qc_review";
  const isEval = taskType === "model_eval";
  const activeSteps = isQc ? QC_STEPS : isEval ? EVAL_STEPS : STEPS;

  const operators = useMemo(
    () => (allUsers ?? []).filter((u: UserType) => u.role === "operator" && u.is_active),
    [allUsers],
  );

  const filteredOperators = useMemo(() => {
    if (!colOperatorQuery.trim()) return operators;
    const q = colOperatorQuery.toLowerCase();
    return operators.filter(
      (o) =>
        o.display_name.toLowerCase().includes(q) ||
        o.email.toLowerCase().includes(q),
    );
  }, [operators, colOperatorQuery]);

  function toggleOperator(id: string) {
    setColSelectedOperatorIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function selectAllOperators() {
    setColSelectedOperatorIds(new Set(operators.map((o) => o.id)));
  }

  function selectNoOperators() {
    setColSelectedOperatorIds(new Set());
    setColOperatorQuery("");
  }

  function reset() {
    setStep(0);
    setName("");
    setDescription("");
    setTaskType("data_collection");
    setSetupNotes("");
    setObjectsList([]);
    setObjectInput("");
    setExpectedActions([]);
    setActionInput("");
    setRobotConfig(null);
    setQcSourceTaskIds([]);
    setQcFilter("unreviewed");
    setQcReviewerIds(new Set());
    setModelId(null);
    setTrialTimeoutSecs("");
    setCustomDimensions([]);
    setDimKeyInput("");
    setDimNameInput("");
    setDimDescInput("");
    setColTargetEpisodes("");
    setColPriority("0");
    setColDueDate("");
    setColSelectedOperatorIds(new Set());
    setColOperatorQuery("");
  }

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (open && initialData) {
      setName(initialData.name ?? "");
      setDescription(initialData.description ?? "");
      setTaskType(initialData.taskType ?? "data_collection");
      setObjectsList(initialData.objectsList ?? []);
      setExpectedActions(initialData.expectedActions ?? []);
      setSetupNotes(initialData.setupNotes ?? "");
      setRobotConfig(initialData.robotConfig ?? null);
      setQcSourceTaskIds(initialData.qcSourceTaskIds ?? []);
      setQcFilter(initialData.qcFilter ?? "unreviewed");
      setModelId(initialData.modelId ?? null);
      if (initialData.evalCriteria) {
        setTrialTimeoutSecs(initialData.evalCriteria.trial_timeout_secs?.toString() ?? "");
        setCustomDimensions(initialData.evalCriteria.custom_dimensions ?? []);
      }
      setStep(0);
    }
  }, [open]);

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen) reset();
    onOpenChange(nextOpen);
  }

  function addObject() {
    const trimmed = objectInput.trim();
    if (trimmed && !objectsList.includes(trimmed)) {
      setObjectsList([...objectsList, trimmed]);
      setObjectInput("");
    }
  }

  function removeObject(index: number) {
    setObjectsList(objectsList.filter((_, i) => i !== index));
  }

  function handleObjectKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      addObject();
    }
  }

  function addAction() {
    const trimmed = actionInput.trim();
    if (trimmed) {
      setExpectedActions([...expectedActions, trimmed]);
      setActionInput("");
    }
  }

  function removeAction(index: number) {
    setExpectedActions(expectedActions.filter((_, i) => i !== index));
  }

  function handleActionKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      addAction();
    }
  }

  function addDimension() {
    const key = dimKeyInput.trim();
    const dimName = dimNameInput.trim();
    if (!key || !dimName) return;
    if (customDimensions.some((d) => d.key === key)) return;
    setCustomDimensions([...customDimensions, { key, name: dimName, description: dimDescInput.trim() }]);
    setDimKeyInput("");
    setDimNameInput("");
    setDimDescInput("");
  }

  function handleDimKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      addDimension();
    }
  }

  function canGoNext(): boolean {
    if (step === 0) return name.trim().length >= 3;
    if (isQc) {
      if (step === 1) return qcSourceTaskIds.length > 0;
      return true;
    }
    if (isEval) {
      if (step === 1) return modelId !== null;
    }
    // Collections step: if operators selected, target is required
    if (step === 3 && !isQc && colSelectedOperatorIds.size > 0) {
      const target = parseInt(colTargetEpisodes, 10);
      return target > 0;
    }
    return true;
  }

  function handleNext() {
    setStep(step + 1);
  }

  function handleBack() {
    setStep(step - 1);
  }

  async function handleCreate() {
    const payload: TaskCreatePayload = {
      name: name.trim(),
      task_type: taskType,
    };

    if (description.trim()) payload.description = description.trim();
    if (setupNotes.trim()) payload.setup_notes = setupNotes.trim();

    if (isEval) {
      if (modelId) payload.model_id = modelId;
      payload.eval_criteria = {
        schema_version: 1,
        trial_timeout_secs: trialTimeoutSecs ? parseInt(trialTimeoutSecs, 10) : null,
        custom_dimensions: customDimensions,
      };
      if (robotConfig) {
        payload.robot_config = robotConfig as unknown as Record<string, unknown>;
      }
    } else if (isQc) {
      if (qcSourceTaskIds.length > 0) {
        payload.qc_config = {
          source_task_ids: qcSourceTaskIds,
          qc_filter: qcFilter,
        };
      }
    } else {
      if (objectsList.length > 0) payload.objects_list = objectsList;
      if (expectedActions.length > 0) payload.expected_action_sequence = expectedActions;
      if (robotConfig) {
        payload.robot_config = robotConfig as unknown as Record<string, unknown>;
      }
    }

    try {
      const newTask = await createTask.mutateAsync(payload);
      toast.success("Task created", {
        description: `"${payload.name}" has been created.`,
      });

      // Set reviewers if any were selected for QC tasks
      if (taskType === "qc_review" && qcReviewerIds.size > 0) {
        try {
          await setTaskReviewers.mutateAsync({
            taskId: newTask.id,
            reviewerIds: Array.from(qcReviewerIds),
          });
        } catch {
          toast.warning("Task created but failed to assign reviewers", {
            description: "You can add reviewers from the task detail page.",
          });
        }
      }

      // Batch-create collections if operators were selected
      if (!isQc && colSelectedOperatorIds.size > 0) {
        const target = parseInt(colTargetEpisodes, 10);
        if (target > 0) {
          try {
            const collections = await batchCreateCollections.mutateAsync({
              task_id: newTask.id,
              target_episodes: isEval ? 0 : target,
              target_trials: isEval ? target : undefined,
              operator_ids: Array.from(colSelectedOperatorIds),
              priority: parseInt(colPriority, 10) || 0,
              due_date: colDueDate || undefined,
            });
            toast.success(
              `Created ${collections.length} collection${collections.length === 1 ? "" : "s"}`,
            );
          } catch (err) {
            toast.warning("Task created but failed to create collections", {
              description: err instanceof Error
                ? err.message
                : "You can create collections from the task detail page.",
            });
          }
        }
      }

      handleOpenChange(false);
    } catch (err) {
      toast.error("Failed to create task", {
        description: err instanceof Error ? err.message : "Unknown error",
      });
    }
  }

  const typeLabel =
    TASK_TYPES.find((t) => t.value === taskType)?.label ?? taskType;

  const activeModels = (allModels ?? []).filter((m) => m.is_active);
  const selectedModel = activeModels.find((m) => m.id === modelId);

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-w-4xl">
        <DialogHeader>
          <DialogTitle>Create Task</DialogTitle>
          <DialogDescription>
            {activeSteps[step]}
          </DialogDescription>
        </DialogHeader>

        <StepIndicator current={step} total={activeSteps.length} />

        {/* Step 0: Name & Description (all types) */}
        {step === 0 && (
          <div className="space-y-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">
                Task Name <span className="text-destructive">*</span>
              </label>
              <Input
                placeholder="e.g., Pick up cups from table"
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoFocus
              />
              {name.length > 0 && name.trim().length < 3 && (
                <p className="text-xs text-destructive">
                  Name must be at least 3 characters.
                </p>
              )}
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">Description</label>
              <Textarea
                placeholder="Describe what this task involves..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="min-h-20"
              />
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">Task Type</label>
              <Select value={taskType} onValueChange={(v) => { setTaskType(v); setStep(0); }}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TASK_TYPES.map((t) => (
                    <SelectItem key={t.value} value={t.value}>
                      {t.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        )}

        {/* Step 1: Objects & Setup (data_collection / dagger) */}
        {step === 1 && !isQc && !isEval && (
          <div className="space-y-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">Objects</label>
              <div className="flex gap-2">
                <Input
                  placeholder="Add an object (e.g., red cup)"
                  value={objectInput}
                  onChange={(e) => setObjectInput(e.target.value)}
                  onKeyDown={handleObjectKeyDown}
                  autoFocus
                />
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  onClick={addObject}
                  disabled={!objectInput.trim()}
                >
                  <Plus className="size-4" />
                </Button>
              </div>

              {objectsList.length > 0 && (
                <div className="flex flex-wrap gap-2 mt-2">
                  {objectsList.map((obj, i) => (
                    <Badge key={i} variant="chip" className="gap-1 pr-1.5">
                      {obj}
                      <button
                        type="button"
                        onClick={() => removeObject(i)}
                        className="ml-1 rounded-full p-0.5 hover:bg-foreground/10 transition-colors"
                      >
                        <X className="size-3" />
                      </button>
                    </Badge>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">Expected Action Sequence</label>
              <p className="text-xs text-muted-foreground">
                Ordered steps for a successful episode. Used by AI narration to identify what the robot should be doing.
              </p>
              <div className="flex gap-2">
                <Input
                  placeholder="Add a step (e.g., Reach toward red cup)"
                  value={actionInput}
                  onChange={(e) => setActionInput(e.target.value)}
                  onKeyDown={handleActionKeyDown}
                />
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  onClick={addAction}
                  disabled={!actionInput.trim()}
                >
                  <Plus className="size-4" />
                </Button>
              </div>

              {expectedActions.length > 0 && (
                <ol className="space-y-1 mt-2">
                  {expectedActions.map((action, i) => (
                    <li
                      key={i}
                      className="flex items-center gap-2 text-sm rounded-md bg-secondary/50 px-2.5 py-1.5"
                    >
                      <span className="text-xs font-mono text-muted-foreground shrink-0 w-5">
                        {i + 1}.
                      </span>
                      <span className="flex-1">{action}</span>
                      <button
                        type="button"
                        onClick={() => removeAction(i)}
                        className="rounded-full p-0.5 hover:bg-foreground/10 transition-colors shrink-0"
                      >
                        <X className="size-3" />
                      </button>
                    </li>
                  ))}
                </ol>
              )}
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">Setup Notes</label>
              <Textarea
                placeholder="Setup instructions for operators..."
                value={setupNotes}
                onChange={(e) => setSetupNotes(e.target.value)}
                className="min-h-24"
              />
            </div>
          </div>
        )}

        {/* Step 1: Source Tasks (qc_review) */}
        {step === 1 && isQc && (
          <div className="space-y-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">
                Source Tasks <span className="text-destructive">*</span>
              </label>
              <p className="text-xs text-muted-foreground">
                Select which data collection tasks to review episodes from.
              </p>
              {(() => {
                const dcTasks = (allTasks ?? []).filter(
                  (t) => t.task_type === "data_collection" && !t.is_archived,
                );
                if (dcTasks.length === 0) {
                  return (
                    <p className="text-sm text-muted-foreground py-4 text-center border rounded-md">
                      No data collection tasks available.
                    </p>
                  );
                }
                return (
                  <div className="space-y-1 overflow-y-auto max-h-[200px] rounded-md border border-border p-2">
                    {dcTasks.map((t) => (
                      <label
                        key={t.id}
                        className={cn(
                          "flex items-center gap-3 px-2 py-1.5 rounded-md cursor-pointer transition-colors",
                          qcSourceTaskIds.includes(t.id)
                            ? "bg-highlight-soft"
                            : "hover:bg-hover",
                        )}
                      >
                        <Checkbox
                          checked={qcSourceTaskIds.includes(t.id)}
                          onCheckedChange={(checked) => {
                            if (checked) {
                              setQcSourceTaskIds([...qcSourceTaskIds, t.id]);
                            } else {
                              setQcSourceTaskIds(qcSourceTaskIds.filter((id) => id !== t.id));
                            }
                          }}
                        />
                        <span className="text-sm font-medium">{t.name}</span>
                      </label>
                    ))}
                  </div>
                );
              })()}
            </div>
            <div className="space-y-2">
              <label className="text-sm font-medium">QC Filter</label>
              <Select value={qcFilter} onValueChange={(v) => setQcFilter(v as typeof qcFilter)}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="unreviewed">Unreviewed</SelectItem>
                  <SelectItem value="flagged_only">Flagged Only</SelectItem>
                  <SelectItem value="all">All</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
        )}

        {/* Step 1: Model & Eval Config (model_eval) */}
        {step === 1 && isEval && (
          <div className="space-y-5">
            {/* Model selection */}
            <div className="space-y-2">
              <label className="text-sm font-medium">
                Model <span className="text-destructive">*</span>
              </label>
              {activeModels.length === 0 ? (
                <p className="text-sm text-muted-foreground py-4 text-center border rounded-md">
                  No active models registered. Add a model from the Models page first.
                </p>
              ) : (
                <Select value={modelId ?? ""} onValueChange={setModelId}>
                  <SelectTrigger>
                    <SelectValue placeholder="Select a model to evaluate" />
                  </SelectTrigger>
                  <SelectContent>
                    {activeModels.map((m) => (
                      <SelectItem key={m.id} value={m.id}>
                        <span className="flex items-center gap-2">
                          {m.name}
                          {m.version && (
                            <span className="text-muted-foreground text-xs">v{m.version}</span>
                          )}
                          <Badge variant="inline" className="text-[10px]">
                            {m.model_type}
                          </Badge>
                        </span>
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>

            {/* Trial timeout */}
            <div className="space-y-2">
              <label className="text-sm font-medium">
                Trial Timeout{" "}
                <span className="text-muted-foreground font-normal">(seconds, optional)</span>
              </label>
              <p className="text-xs text-muted-foreground">
                How long before a trial auto-terminates. Leave empty for no timeout.
              </p>
              <Input
                type="number"
                min={1}
                placeholder="e.g., 120"
                value={trialTimeoutSecs}
                onChange={(e) => setTrialTimeoutSecs(e.target.value)}
                className="max-w-[200px]"
              />
            </div>

            {/* Setup notes */}
            <div className="space-y-2">
              <label className="text-sm font-medium">
                Setup Notes{" "}
                <span className="text-muted-foreground font-normal">(optional)</span>
              </label>
              <Textarea
                placeholder="Setup instructions for operators..."
                value={setupNotes}
                onChange={(e) => setSetupNotes(e.target.value)}
                className="min-h-20"
              />
            </div>

            {/* Custom eval dimensions */}
            <div className="space-y-2">
              <label className="text-sm font-medium">
                Custom Eval Dimensions{" "}
                <span className="text-muted-foreground font-normal">(optional)</span>
              </label>
              <p className="text-xs text-muted-foreground">
                Add task-specific scoring dimensions beyond the standard success/partial/failure rubric.
              </p>

              {customDimensions.length > 0 && (
                <div className="space-y-1.5">
                  {customDimensions.map((dim, i) => (
                    <div
                      key={dim.key}
                      className="flex items-center gap-2 text-sm rounded-md bg-secondary/50 px-2.5 py-1.5"
                    >
                      <div className="flex-1 min-w-0">
                        <span className="font-mono text-xs text-muted-foreground">{dim.key}</span>
                        <span className="mx-1.5 text-muted-foreground">&mdash;</span>
                        <span className="font-medium">{dim.name}</span>
                        {dim.description && (
                          <span className="text-muted-foreground text-xs ml-1.5">
                            ({dim.description})
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => setCustomDimensions(customDimensions.filter((_, idx) => idx !== i))}
                        className="rounded-full p-0.5 hover:bg-foreground/10 transition-colors shrink-0"
                      >
                        <X className="size-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-3 gap-2">
                <Input
                  placeholder="key (e.g., grasp_quality)"
                  value={dimKeyInput}
                  onChange={(e) => setDimKeyInput(e.target.value)}
                  onKeyDown={handleDimKeyDown}
                />
                <Input
                  placeholder="Display name"
                  value={dimNameInput}
                  onChange={(e) => setDimNameInput(e.target.value)}
                  onKeyDown={handleDimKeyDown}
                />
                <Input
                  placeholder="Description (optional)"
                  value={dimDescInput}
                  onChange={(e) => setDimDescInput(e.target.value)}
                  onKeyDown={handleDimKeyDown}
                />
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!dimKeyInput.trim() || !dimNameInput.trim()}
                onClick={addDimension}
              >
                <Plus className="size-3.5" />
                Add Dimension
              </Button>
            </div>
          </div>
        )}

        {/* Step 2: Robot Config (data_collection / dagger / model_eval) */}
        {step === 2 && !isQc && (
          <RobotConfigStep value={robotConfig} onChange={setRobotConfig} />
        )}

        {/* Step 2: Reviewers (qc_review) */}
        {step === 2 && isQc && (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label className="text-sm font-medium">
                Reviewers{" "}
                <span className="text-muted-foreground font-normal">
                  ({qcReviewerIds.size} selected, optional)
                </span>
              </label>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-6 text-xs"
                  onClick={() =>
                    setQcReviewerIds(
                      new Set(
                        (allUsers ?? [])
                          .filter((u: UserType) => u.is_active)
                          .map((u: UserType) => u.id),
                      ),
                    )
                  }
                >
                  All
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-6 text-xs"
                  onClick={() => setQcReviewerIds(new Set())}
                >
                  None
                </Button>
              </div>
            </div>
            <div className="space-y-1 overflow-y-auto max-h-[240px] rounded-md border border-border p-2">
              {(allUsers ?? [])
                .filter((u: UserType) => u.is_active)
                .map((u: UserType) => (
                  <label
                    key={u.id}
                    className={cn(
                      "flex items-center gap-3 px-2 py-1.5 rounded-md cursor-pointer transition-colors",
                      qcReviewerIds.has(u.id)
                        ? "bg-highlight-soft"
                        : "hover:bg-hover",
                    )}
                  >
                    <Checkbox
                      checked={qcReviewerIds.has(u.id)}
                      onCheckedChange={() => {
                        setQcReviewerIds((prev) => {
                          const next = new Set(prev);
                          if (next.has(u.id)) next.delete(u.id);
                          else next.add(u.id);
                          return next;
                        });
                      }}
                    />
                    <div className="min-w-0 flex-1">
                      <span className="text-sm font-medium">{u.display_name}</span>
                      <span className="text-xs text-muted-foreground ml-2">{u.email}</span>
                    </div>
                  </label>
                ))}
            </div>
          </div>
        )}

        {/* Step 3: Collections (data_collection / dagger / model_eval — optional) */}
        {step === 3 && !isQc && (
          <div className="space-y-4">
            <p className="text-sm text-muted-foreground">
              Optionally create collections now, or skip and add them later.
              Each selected operator gets their own collection.
            </p>

            {/* Target Episodes/Trials + Priority + Due Date */}
            <div className="grid grid-cols-3 gap-3">
              <div className="space-y-2">
                <label className="text-sm font-medium">
                  {isEval ? "Trials" : "Episodes"}
                </label>
                <Input
                  type="number"
                  min={1}
                  value={colTargetEpisodes}
                  onChange={(e) => setColTargetEpisodes(e.target.value)}
                  placeholder={isEval ? "20" : "50"}
                />
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium">Priority</label>
                <Select value={colPriority} onValueChange={setColPriority}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="0">No priority</SelectItem>
                    <SelectItem value="1">Low</SelectItem>
                    <SelectItem value="2">Medium</SelectItem>
                    <SelectItem value="3">High</SelectItem>
                    <SelectItem value="4">Urgent</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium">Due Date</label>
                <Input
                  type="date"
                  value={colDueDate}
                  onChange={(e) => setColDueDate(e.target.value)}
                />
              </div>
            </div>

            <Separator />

            {/* Operator Selection */}
            <div className="space-y-2 min-h-0 flex flex-col">
              <div className="flex items-center justify-between">
                <label className="text-sm font-medium">
                  Operators{" "}
                  <span className="text-muted-foreground font-normal">
                    ({colSelectedOperatorIds.size} selected)
                  </span>
                </label>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-6 text-xs"
                    onClick={selectAllOperators}
                  >
                    All
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-6 text-xs"
                    onClick={selectNoOperators}
                  >
                    None
                  </Button>
                </div>
              </div>

              <div className="rounded-md border border-border">
                {/* Search */}
                <div className="flex items-center gap-2 px-2.5 py-2 border-b border-border">
                  <Search className="size-3.5 text-muted-foreground shrink-0" />
                  <input
                    value={colOperatorQuery}
                    onChange={(e) => setColOperatorQuery(e.target.value)}
                    placeholder="Search operators..."
                    className="flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
                  />
                  {colOperatorQuery && (
                    <button
                      type="button"
                      onClick={() => setColOperatorQuery("")}
                      className="text-muted-foreground hover:text-foreground"
                    >
                      <X className="size-3" />
                    </button>
                  )}
                </div>

                <div className="overflow-y-auto max-h-[200px] p-2 space-y-1">
                  {filteredOperators.length === 0 ? (
                    <p className="text-sm text-muted-foreground py-4 text-center">
                      {colOperatorQuery ? "No matching operators" : "No active operators found."}
                    </p>
                  ) : (
                    filteredOperators.map((op) => (
                      <label
                        key={op.id}
                        className={cn(
                          "flex items-center gap-3 px-2 py-1.5 rounded-md cursor-pointer transition-colors",
                          colSelectedOperatorIds.has(op.id)
                            ? "bg-highlight-soft"
                            : "hover:bg-hover",
                        )}
                      >
                        <Checkbox
                          checked={colSelectedOperatorIds.has(op.id)}
                          onCheckedChange={() => toggleOperator(op.id)}
                        />
                        <div className="min-w-0 flex-1">
                          <span className="text-sm font-medium">
                            {op.display_name}
                          </span>
                          <span className="text-xs text-muted-foreground ml-2">
                            {op.email}
                          </span>
                        </div>
                      </label>
                    ))
                  )}
                </div>
              </div>

              {/* Selected badges */}
              {colSelectedOperatorIds.size > 0 && (
                <div className="flex flex-wrap gap-1">
                  {Array.from(colSelectedOperatorIds).map((id) => {
                    const op = operators.find((o) => o.id === id);
                    return (
                      <Badge
                        key={id}
                        variant="chip"
                        className="bg-highlight-soft text-highlight cursor-pointer"
                        onClick={() => toggleOperator(id)}
                      >
                        {op?.display_name ?? id.slice(0, 8)} x
                      </Badge>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Preview */}
            {colSelectedOperatorIds.size > 0 && colTargetEpisodes && (
              <p className="text-xs text-muted-foreground">
                Will create{" "}
                <span className="font-medium text-foreground">
                  {colSelectedOperatorIds.size}
                </span>{" "}
                collection{colSelectedOperatorIds.size === 1 ? "" : "s"}, each with{" "}
                {colTargetEpisodes} target {isEval ? "trials" : "episodes"}.
              </p>
            )}
          </div>
        )}

        {/* Final step: Review & Create */}
        {step === activeSteps.length - 1 && (
          <div className="space-y-4">
            <div className="rounded-lg border border-border p-4 space-y-3">
              <div>
                <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                  Name
                </span>
                <p className="text-sm font-medium">{name}</p>
              </div>

              <div>
                <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                  Type
                </span>
                <div className="mt-0.5">
                  <Badge variant="chip">{typeLabel}</Badge>
                </div>
              </div>

              {description.trim() && (
                <div>
                  <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                    Description
                  </span>
                  <p className="text-sm text-foreground">{description}</p>
                </div>
              )}

              {/* QC-specific review summary */}
              {isQc && (
                <>
                  <div>
                    <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                      Source Tasks
                    </span>
                    <div className="flex flex-wrap gap-1.5 mt-1">
                      {qcSourceTaskIds.map((id) => {
                        const t = (allTasks ?? []).find((t) => t.id === id);
                        return (
                          <Badge key={id} variant="inline">
                            {t?.name ?? id.slice(0, 8)}
                          </Badge>
                        );
                      })}
                    </div>
                  </div>

                  <div>
                    <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                      QC Filter
                    </span>
                    <div className="mt-0.5">
                      <Badge variant="chip">{qcFilter}</Badge>
                    </div>
                  </div>

                  {qcReviewerIds.size > 0 && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Reviewers
                      </span>
                      <div className="flex flex-wrap gap-1.5 mt-1">
                        {Array.from(qcReviewerIds).map((id) => {
                          const u = (allUsers ?? []).find((u: UserType) => u.id === id);
                          return (
                            <Badge key={id} variant="inline">
                              {u?.display_name ?? id.slice(0, 8)}
                            </Badge>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* Model eval review summary */}
              {isEval && (
                <>
                  <div>
                    <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                      Model
                    </span>
                    <div className="mt-0.5">
                      {selectedModel ? (
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-medium">{selectedModel.name}</span>
                          {selectedModel.version && (
                            <span className="text-xs text-muted-foreground">v{selectedModel.version}</span>
                          )}
                          <Badge variant="inline">{selectedModel.model_type}</Badge>
                        </div>
                      ) : (
                        <span className="text-sm text-muted-foreground">None selected</span>
                      )}
                    </div>
                  </div>

                  {trialTimeoutSecs && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Trial Timeout
                      </span>
                      <p className="text-sm">{trialTimeoutSecs} seconds</p>
                    </div>
                  )}

                  {customDimensions.length > 0 && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Custom Dimensions
                      </span>
                      <div className="flex flex-wrap gap-1.5 mt-1">
                        {customDimensions.map((d) => (
                          <Badge key={d.key} variant="inline">
                            {d.name}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  {setupNotes.trim() && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Setup Notes
                      </span>
                      <p className="text-sm text-foreground whitespace-pre-wrap">
                        {setupNotes}
                      </p>
                    </div>
                  )}

                  {robotConfig && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Robot Config
                      </span>
                      <div className="mt-1 space-y-1 text-sm">
                        <p>
                          <span className="text-muted-foreground">Type:</span>{" "}
                          {ROBOT_TYPE_LABELS[robotConfig.robot_type]}
                        </p>
                        {robotConfig.arm_platform && (
                          <p>
                            <span className="text-muted-foreground">Arm:</span>{" "}
                            {ARM_PLATFORM_LABELS[robotConfig.arm_platform]}
                          </p>
                        )}
                        <p>
                          <span className="text-muted-foreground">Cameras:</span>{" "}
                          {robotConfig.cameras.map((c) => c.name).join(", ")}
                        </p>
                        {robotConfig.training_target && (
                          <p>
                            <span className="text-muted-foreground">Target:</span>{" "}
                            {TRAINING_TARGET_LABELS[robotConfig.training_target]}
                          </p>
                        )}
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* Data collection / dagger review summary */}
              {!isQc && !isEval && (
                <>
                  {objectsList.length > 0 && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Objects
                      </span>
                      <div className="flex flex-wrap gap-1.5 mt-1">
                        {objectsList.map((obj, i) => (
                          <Badge key={i} variant="inline">
                            {obj}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  {expectedActions.length > 0 && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Expected Action Sequence
                      </span>
                      <ol className="mt-1 space-y-0.5 text-sm list-decimal list-inside">
                        {expectedActions.map((action, i) => (
                          <li key={i}>{action}</li>
                        ))}
                      </ol>
                    </div>
                  )}

                  {setupNotes.trim() && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Setup Notes
                      </span>
                      <p className="text-sm text-foreground whitespace-pre-wrap">
                        {setupNotes}
                      </p>
                    </div>
                  )}

                  {robotConfig && (
                    <div>
                      <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                        Robot Config
                      </span>
                      <div className="mt-1 space-y-1 text-sm">
                        <p>
                          <span className="text-muted-foreground">Type:</span>{" "}
                          {ROBOT_TYPE_LABELS[robotConfig.robot_type]}
                        </p>
                        {robotConfig.arm_platform && (
                          <p>
                            <span className="text-muted-foreground">Arm:</span>{" "}
                            {ARM_PLATFORM_LABELS[robotConfig.arm_platform]}
                          </p>
                        )}
                        <p>
                          <span className="text-muted-foreground">Cameras:</span>{" "}
                          {robotConfig.cameras.map((c) => c.name).join(", ")}
                        </p>
                        {robotConfig.training_target && (
                          <p>
                            <span className="text-muted-foreground">Target:</span>{" "}
                            {TRAINING_TARGET_LABELS[robotConfig.training_target]}
                          </p>
                        )}
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* Collections summary (data_collection / dagger / model_eval) */}
              {!isQc && colSelectedOperatorIds.size > 0 && (
                <div>
                  <span className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                    Collections
                  </span>
                  <div className="mt-1 space-y-1 text-sm">
                    <p>
                      <span className="text-muted-foreground">Operators:</span>{" "}
                      {colSelectedOperatorIds.size}
                    </p>
                    <div className="flex flex-wrap gap-1 mt-1">
                      {Array.from(colSelectedOperatorIds).map((id) => {
                        const op = operators.find((o) => o.id === id);
                        return (
                          <Badge key={id} variant="inline">
                            {op?.display_name ?? id.slice(0, 8)}
                          </Badge>
                        );
                      })}
                    </div>
                    {colTargetEpisodes && (
                      <p>
                        <span className="text-muted-foreground">
                          Target {isEval ? "Trials" : "Episodes"}:
                        </span>{" "}
                        {colTargetEpisodes} each
                      </p>
                    )}
                    {parseInt(colPriority, 10) > 0 && (
                      <p>
                        <span className="text-muted-foreground">Priority:</span>{" "}
                        {["", "Low", "Medium", "High", "Urgent"][parseInt(colPriority, 10)]}
                      </p>
                    )}
                    {colDueDate && (
                      <p>
                        <span className="text-muted-foreground">Due:</span> {colDueDate}
                      </p>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Footer with navigation buttons */}
        <DialogFooter>
          <div className="flex w-full justify-between">
            <div>
              {step > 0 && (
                <Button type="button" variant="ghost" onClick={handleBack}>
                  Back
                </Button>
              )}
            </div>
            <div>
              {step < activeSteps.length - 1 ? (
                <Button
                  type="button"
                  variant="default"
                  onClick={handleNext}
                  disabled={!canGoNext()}
                >
                  Next
                </Button>
              ) : (
                <Button
                  type="button"
                  variant="highlight"
                  onClick={handleCreate}
                  disabled={createTask.isPending || batchCreateCollections.isPending}
                >
                  {(createTask.isPending || batchCreateCollections.isPending) && (
                    <Loader2 className="size-4 animate-spin" />
                  )}
                  {createTask.isPending
                    ? "Creating Task..."
                    : batchCreateCollections.isPending
                      ? "Creating Collections..."
                      : "Create Task"}
                </Button>
              )}
            </div>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
