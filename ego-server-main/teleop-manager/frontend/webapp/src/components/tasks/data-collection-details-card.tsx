// Data-collection task details card with inline editing for description,
// objects, actions, setup notes, and robot config.

import { useState } from "react";
import { toast } from "sonner";
import { Loader2, Pencil, Plus, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { useUpdateTask } from "@/lib/api/tasks";
import { RobotConfigDisplay } from "@/components/tasks/robot-config-display";
import { RobotConfigStep } from "@/components/tasks/robot-config-step";
import { DetailSection } from "@/components/tasks/detail-section";
import { cn } from "@/lib/utils";
import { isStructuredRobotConfig } from "@/lib/robot-config";
import type { RobotConfig } from "@/lib/robot-config";
import type { Task } from "@/lib/types";

export function DataCollectionDetailsCard({ task }: { task: Task }) {
  const taskId = task.id;
  const isReadOnly = task.is_archived;
  const updateTask = useUpdateTask();

  const [editingField, setEditingField] = useState<string | null>(null);
  const [draftValue, setDraftValue] = useState("");
  const [draftObjects, setDraftObjects] = useState<string[]>([]);
  const [objectInput, setObjectInput] = useState("");
  const [draftActions, setDraftActions] = useState<string[]>([]);
  const [actionInput, setActionInput] = useState("");
  const [editingConfig, setEditingConfig] = useState(false);
  const [draftConfig, setDraftConfig] = useState<RobotConfig | null>(null);

  // Don't render the card if there's nothing to show and task is archived
  if (
    isReadOnly &&
    !task.description &&
    !task.objects_list?.length &&
    !task.expected_action_sequence?.length &&
    !task.setup_notes &&
    !task.robot_config
  ) {
    return null;
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {(task.description || !isReadOnly) && (
          <DetailSection label="Description">
            {editingField === "description" ? (
              <div className="space-y-2">
                <Textarea
                  value={draftValue}
                  onChange={(e) => setDraftValue(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") setEditingField(null);
                  }}
                  autoFocus
                  className="text-sm"
                  rows={4}
                />
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="highlight"
                    disabled={updateTask.isPending}
                    onClick={() => {
                      updateTask.mutate(
                        { id: taskId, payload: { description: draftValue || null } },
                        {
                          onSuccess: () => {
                            setEditingField(null);
                            toast.success("Description updated");
                          },
                          onError: (err) => toast.error(err.message),
                        },
                      );
                    }}
                  >
                    Save
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setEditingField(null)}>
                    Cancel
                  </Button>
                </div>
              </div>
            ) : task.description ? (
              <p
                className={cn(
                  "text-sm text-foreground leading-relaxed flex items-start gap-1.5",
                  !isReadOnly && "cursor-pointer hover:text-foreground/80 transition-colors group",
                )}
                onClick={() => {
                  if (isReadOnly) return;
                  setEditingField("description");
                  setDraftValue(task.description ?? "");
                }}
              >
                <span>{task.description}</span>
                {!isReadOnly && (
                  <Pencil className="size-3 mt-0.5 shrink-0 opacity-0 group-hover:opacity-50 transition-opacity" />
                )}
              </p>
            ) : (
              <button
                type="button"
                className="text-sm text-muted-foreground hover:text-foreground transition-colors flex items-center gap-1.5"
                onClick={() => {
                  setEditingField("description");
                  setDraftValue("");
                }}
              >
                <Plus className="size-3.5" />
                Add description
              </button>
            )}
          </DetailSection>
        )}

        {(task.objects_list?.length || task.expected_action_sequence?.length || !isReadOnly) ? (
          <div className="grid grid-cols-2 gap-6">
            {/* Left: Objects */}
            {(task.objects_list?.length || !isReadOnly) ? (
              <DetailSection label="Objects">
                {editingField === "objects" ? (
                  <div className="space-y-2">
                    <div className="flex flex-wrap gap-1.5">
                      {draftObjects.map((obj, i) => (
                        <Badge key={i} variant="pill" className="gap-1">
                          {obj}
                          <button
                            type="button"
                            className="hover:text-destructive"
                            onClick={() => setDraftObjects(draftObjects.filter((_, idx) => idx !== i))}
                          >
                            <X className="size-3" />
                          </button>
                        </Badge>
                      ))}
                    </div>
                    <div className="flex items-center gap-2">
                      <Input
                        value={objectInput}
                        onChange={(e) => setObjectInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && objectInput.trim()) {
                            e.preventDefault();
                            setDraftObjects([...draftObjects, objectInput.trim()]);
                            setObjectInput("");
                          }
                          if (e.key === "Escape") setEditingField(null);
                        }}
                        placeholder="Type and press Enter to add"
                        className="text-sm"
                      />
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        size="sm"
                        variant="highlight"
                        disabled={updateTask.isPending}
                        onClick={() => {
                          updateTask.mutate(
                            { id: taskId, payload: { objects_list: draftObjects.length > 0 ? draftObjects : null } },
                            {
                              onSuccess: () => {
                                setEditingField(null);
                                toast.success("Objects updated");
                              },
                              onError: (err) => toast.error(err.message),
                            },
                          );
                        }}
                      >
                        Save
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => setEditingField(null)}>
                        Cancel
                      </Button>
                    </div>
                  </div>
                ) : task.objects_list?.length ? (
                  <ul
                    className={cn("space-y-1", !isReadOnly && "cursor-pointer group")}
                    onClick={() => {
                      if (isReadOnly) return;
                      setEditingField("objects");
                      setDraftObjects(task.objects_list ?? []);
                      setObjectInput("");
                    }}
                  >
                    {(task.objects_list ?? []).map((obj, i) => (
                      <li
                        key={i}
                        className="text-sm text-foreground flex items-center gap-2"
                      >
                        <span className="size-1.5 rounded-full bg-muted-foreground/40" />
                        {obj}
                      </li>
                    ))}
                    {!isReadOnly && (
                      <Pencil className="size-3 opacity-0 group-hover:opacity-50 transition-opacity text-muted-foreground" />
                    )}
                  </ul>
                ) : (
                  <button
                    type="button"
                    className="text-sm text-muted-foreground hover:text-foreground transition-colors flex items-center gap-1.5"
                    onClick={() => {
                      setEditingField("objects");
                      setDraftObjects([]);
                      setObjectInput("");
                    }}
                  >
                    <Plus className="size-3.5" />
                    Add objects
                  </button>
                )}
              </DetailSection>
            ) : null}

            {/* Right: Expected Steps */}
            {(task.expected_action_sequence?.length || !isReadOnly) ? (
              <div className="space-y-1.5">
                <div className="flex items-center gap-2">
                  <h3 className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                    Expected Steps
                  </h3>
                  {editingField !== "actions" && !isReadOnly && task.expected_action_sequence?.length ? (
                    <button
                      type="button"
                      className="text-muted-foreground hover:text-foreground transition-colors"
                      onClick={() => {
                        setEditingField("actions");
                        setDraftActions(task.expected_action_sequence ?? []);
                        setActionInput("");
                      }}
                    >
                      <Pencil className="size-3" />
                    </button>
                  ) : null}
                </div>
                <div>
                  {editingField === "actions" ? (
                    <div className="space-y-2">
                      <ol className="list-decimal list-inside space-y-1">
                        {draftActions.map((step, i) => (
                          <li key={i} className="text-sm text-foreground flex items-center gap-2">
                            <span className="flex-1">{step}</span>
                            <button
                              type="button"
                              className="hover:text-destructive shrink-0"
                              onClick={() => setDraftActions(draftActions.filter((_, idx) => idx !== i))}
                            >
                              <X className="size-3" />
                            </button>
                          </li>
                        ))}
                      </ol>
                      <div className="flex items-center gap-2">
                        <Input
                          value={actionInput}
                          onChange={(e) => setActionInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && actionInput.trim()) {
                              e.preventDefault();
                              setDraftActions([...draftActions, actionInput.trim()]);
                              setActionInput("");
                            }
                            if (e.key === "Escape") setEditingField(null);
                          }}
                          placeholder="Type and press Enter to add"
                          className="text-sm"
                        />
                      </div>
                      <div className="flex items-center gap-2">
                        <Button
                          size="sm"
                          variant="highlight"
                          disabled={updateTask.isPending}
                          onClick={() => {
                            updateTask.mutate(
                              { id: taskId, payload: { expected_action_sequence: draftActions.length > 0 ? draftActions : null } },
                              {
                                onSuccess: () => {
                                  setEditingField(null);
                                  toast.success("Expected steps updated");
                                },
                                onError: (err) => toast.error(err.message),
                              },
                            );
                          }}
                        >
                          Save
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => setEditingField(null)}>
                          Cancel
                        </Button>
                      </div>
                    </div>
                  ) : task.expected_action_sequence?.length ? (
                    <ol className="list-decimal list-inside space-y-1">
                      {(task.expected_action_sequence ?? []).map((step, i) => (
                        <li key={i} className="text-sm text-foreground">
                          {step}
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <button
                      type="button"
                      className="text-sm text-muted-foreground hover:text-foreground transition-colors flex items-center gap-1.5"
                      onClick={() => {
                        setEditingField("actions");
                        setDraftActions([]);
                        setActionInput("");
                      }}
                    >
                      <Plus className="size-3.5" />
                      Add expected steps
                    </button>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        {(task.setup_notes || !isReadOnly) && (
          <DetailSection label="Setup Notes">
            {editingField === "setup_notes" ? (
              <div className="space-y-2">
                <Textarea
                  value={draftValue}
                  onChange={(e) => setDraftValue(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") setEditingField(null);
                  }}
                  autoFocus
                  className="text-sm"
                  rows={4}
                />
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="highlight"
                    disabled={updateTask.isPending}
                    onClick={() => {
                      updateTask.mutate(
                        { id: taskId, payload: { setup_notes: draftValue || null } },
                        {
                          onSuccess: () => {
                            setEditingField(null);
                            toast.success("Setup notes updated");
                          },
                          onError: (err) => toast.error(err.message),
                        },
                      );
                    }}
                  >
                    Save
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setEditingField(null)}>
                    Cancel
                  </Button>
                </div>
              </div>
            ) : task.setup_notes ? (
              <p
                className={cn(
                  "text-sm text-foreground whitespace-pre-wrap leading-relaxed flex items-start gap-1.5",
                  !isReadOnly && "cursor-pointer hover:text-foreground/80 transition-colors group",
                )}
                onClick={() => {
                  if (isReadOnly) return;
                  setEditingField("setup_notes");
                  setDraftValue(task.setup_notes ?? "");
                }}
              >
                <span>{task.setup_notes}</span>
                {!isReadOnly && (
                  <Pencil className="size-3 mt-0.5 shrink-0 opacity-0 group-hover:opacity-50 transition-opacity" />
                )}
              </p>
            ) : (
              <button
                type="button"
                className="text-sm text-muted-foreground hover:text-foreground transition-colors flex items-center gap-1.5"
                onClick={() => {
                  setEditingField("setup_notes");
                  setDraftValue("");
                }}
              >
                <Plus className="size-3.5" />
                Add setup notes
              </button>
            )}
          </DetailSection>
        )}

        {(task.robot_config || editingConfig) && (
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <h3 className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
                Robot Config
              </h3>
              {!editingConfig && !isReadOnly && (
                <button
                  type="button"
                  className="text-muted-foreground hover:text-foreground transition-colors"
                  onClick={() => {
                    setDraftConfig(
                      task.robot_config
                        ? (task.robot_config as unknown as RobotConfig)
                        : null,
                    );
                    setEditingConfig(true);
                  }}
                >
                  <Pencil className="size-3" />
                </button>
              )}
            </div>
            <div>
              {editingConfig ? (
                <div className="space-y-3">
                  <RobotConfigStep
                    value={draftConfig}
                    onChange={setDraftConfig}
                  />
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="highlight"
                      disabled={updateTask.isPending}
                      onClick={() => {
                        updateTask.mutate(
                          {
                            id: taskId,
                            payload: {
                              robot_config:
                                draftConfig as unknown as Record<
                                  string,
                                  unknown
                                > | null,
                            },
                          },
                          {
                            onSuccess: () => {
                              toast.success("Robot config updated");
                              setEditingConfig(false);
                            },
                            onError: (err) =>
                              toast.error(err.message),
                          },
                        );
                      }}
                    >
                      {updateTask.isPending ? (
                        <Loader2 className="size-4 animate-spin" />
                      ) : null}
                      Save
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setEditingConfig(false)}
                    >
                      Cancel
                    </Button>
                  </div>
                </div>
              ) : task.robot_config ? (
                <RobotConfigDisplay config={task.robot_config} />
              ) : null}
            </div>
          </div>
        )}
        {!task.robot_config && !editingConfig && !isReadOnly && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setDraftConfig(null);
              setEditingConfig(true);
            }}
          >
            <Plus className="size-3.5" />
            Add Robot Config
          </Button>
        )}

        {task.robot_config && isStructuredRobotConfig(task.robot_config as Record<string, unknown>) && (
          <DetailSection label="Camera Capture">
            <label className="flex items-start gap-2.5 cursor-pointer">
              <Checkbox
                checked={(task.robot_config as unknown as RobotConfig).use_pyrealsense ?? false}
                disabled={isReadOnly || updateTask.isPending}
                onCheckedChange={(checked) => {
                  const current = task.robot_config as unknown as RobotConfig;
                  updateTask.mutate(
                    {
                      id: taskId,
                      payload: {
                        robot_config: {
                          ...current,
                          use_pyrealsense: !!checked,
                        } as unknown as Record<string, unknown>,
                      },
                    },
                    {
                      onSuccess: () => toast.success("Camera capture setting updated"),
                      onError: (err) => toast.error(err.message),
                    },
                  );
                }}
              />
              <div className="space-y-0.5 leading-none">
                <span className="text-sm font-medium">Use RealSense SDK</span>
                <p className="text-xs text-muted-foreground">
                  Enable pyrealsense2 for depth stream access. When off, RealSense cameras
                  use V4L2 with hardware JPEG compression (much lower USB bandwidth).
                </p>
              </div>
            </label>
          </DetailSection>
        )}
      </CardContent>
    </Card>
  );
}
