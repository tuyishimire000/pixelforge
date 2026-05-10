import { useState } from "react";
import { ChevronDown, Pencil, Plus, RefreshCw, Save, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ModelTemplateCard } from "./model-template-card";
import { CameraSpecRow } from "./camera-spec-row";
import { useCameraModules } from "@/lib/api/camera-modules";
import {
  useSavedRobotConfigs,
  useCreateSavedRobotConfig,
  useUpdateSavedRobotConfig,
  useDeleteSavedRobotConfig,
} from "@/lib/api/saved-robot-configs";
import {
  MODEL_TEMPLATES,
  ROBOT_TYPES,
  ARM_PLATFORMS,
  CAMERA_PRESETS,
  TRAINING_TARGETS,
  ROBOT_TYPE_LABELS,
  ARM_PLATFORM_LABELS,
  CAMERA_PRESET_LABELS,
  TRAINING_TARGET_LABELS,
  ARM_PLATFORM_INFO,
  CAMERA_PRESET_SPECS,
  expandTemplate,
  getDofForPlatform,
  type RobotConfig,
  type ModelTemplate,
  type RobotType,
  type ArmPlatform,
  type CameraPreset,
  type TrainingTarget,
  type CameraSpec,
} from "@/lib/robot-config";
import { cn } from "@/lib/utils";

interface RobotConfigStepProps {
  value: RobotConfig | null;
  onChange: (config: RobotConfig | null) => void;
}

const BIMANUAL_PRESETS: CameraPreset[] = [
  "aloha_4cam",
  "bimanual_3cam",
  "custom",
];
const SINGLE_ARM_PRESETS: CameraPreset[] = [
  "single_wrist_top",
  "single_top_only",
  "droid_3cam",
  "single_wrist_only",
  "custom",
];

function filterPresets(robotType: RobotType): CameraPreset[] {
  return robotType === "bimanual" ? BIMANUAL_PRESETS : SINGLE_ARM_PRESETS;
}

export function RobotConfigStep({ value, onChange }: RobotConfigStepProps) {
  const [showManual, setShowManual] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [saveDesc, setSaveDesc] = useState("");
  const [showSaveInput, setShowSaveInput] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [editingPresetId, setEditingPresetId] = useState<string | null>(null);
  const [editPresetName, setEditPresetName] = useState("");
  const [editPresetDesc, setEditPresetDesc] = useState("");
  const [loadedPresetId, setLoadedPresetId] = useState<string | null>(null);

  const { data: cameraModules } = useCameraModules();
  const { data: savedConfigs } = useSavedRobotConfigs();
  const createConfig = useCreateSavedRobotConfig();
  const updateConfig = useUpdateSavedRobotConfig();
  const deleteConfig = useDeleteSavedRobotConfig();

  const hasConfig = value !== null;

  function handleTemplateSelect(template: ModelTemplate) {
    const config = expandTemplate(template);
    // Preserve current arm_platform if set
    if (value?.arm_platform) {
      config.arm_platform = value.arm_platform;
      config.arm_dof = getDofForPlatform(value.arm_platform);
    }
    onChange(config);
    setShowManual(true);
  }

  function handleSavedConfigSelect(config: RobotConfig, presetId: string) {
    onChange({ ...config });
    setLoadedPresetId(presetId);
    setShowManual(true);
  }

  function handleSaveAsPreset() {
    if (!value || !saveName.trim()) return;
    createConfig.mutate(
      { name: saveName.trim(), description: saveDesc.trim() || null, config: value },
      {
        onSuccess: () => {
          toast.success("Config saved as preset");
          setSaveName("");
          setSaveDesc("");
          setShowSaveInput(false);
        },
        onError: (err) => {
          toast.error(err.message || "Failed to save config");
        },
      },
    );
  }

  function handleDeleteSavedConfig(id: string) {
    deleteConfig.mutate(id, {
      onSuccess: () => {
        toast.success("Preset deleted");
        setDeletingId(null);
      },
      onError: (err) => {
        toast.error(err.message || "Failed to delete preset");
        setDeletingId(null);
      },
    });
  }

  function ensureConfig(): RobotConfig {
    if (value) return value;
    const config: RobotConfig = {
      schema_version: 1,
      robot_type: "single_arm",
      arm_platform: null,
      camera_preset: "single_wrist_top",
      cameras:
        CAMERA_PRESET_SPECS["single_wrist_top"]?.map((c) => ({ ...c })) ?? [],
      training_target: null,
      model_template: null,
      arm_dof: null,
      custom_arm_name: null,
    };
    onChange(config);
    return config;
  }

  function handleRobotTypeChange(robotType: RobotType) {
    setLoadedPresetId(null);
    const config = ensureConfig();
    const presets = filterPresets(robotType);
    const newPreset: CameraPreset = presets[0] ?? "custom";
    const cameras =
      newPreset !== "custom"
        ? (CAMERA_PRESET_SPECS[newPreset]?.map((c: CameraSpec) => ({ ...c })) ?? [])
        : config.cameras;
    onChange({
      ...config,
      robot_type: robotType,
      camera_preset: newPreset,
      cameras,
      model_template: null,
    });
  }

  function handleArmPlatformChange(platform: ArmPlatform | "none") {
    setLoadedPresetId(null);
    const config = ensureConfig();
    if (platform === "none") {
      onChange({ ...config, arm_platform: null, arm_dof: null });
    } else {
      onChange({
        ...config,
        arm_platform: platform,
        arm_dof: getDofForPlatform(platform),
      });
    }
  }

  function handleCameraPresetChange(preset: CameraPreset) {
    setLoadedPresetId(null);
    const config = ensureConfig();
    const cameras =
      preset !== "custom"
        ? (CAMERA_PRESET_SPECS[preset]?.map((c) => ({ ...c })) ?? [])
        : config.cameras;
    onChange({
      ...config,
      camera_preset: preset,
      cameras,
      model_template: null,
    });
  }

  function handleTrainingTargetChange(target: TrainingTarget | "none") {
    setLoadedPresetId(null);
    const config = ensureConfig();
    onChange({
      ...config,
      training_target: target === "none" ? null : target,
      model_template: null,
    });
  }

  function handleCameraChange(index: number, camera: CameraSpec) {
    if (!value) return;
    const cameras = [...value.cameras];
    cameras[index] = camera;
    onChange({ ...value, cameras, camera_preset: "custom", model_template: null });
  }

  function handleCameraRemove(index: number) {
    if (!value) return;
    const cameras = value.cameras.filter((_, i) => i !== index);
    onChange({ ...value, cameras, camera_preset: "custom", model_template: null });
  }

  function handleCameraAdd() {
    const config = ensureConfig();
    const cameras = [
      ...config.cameras,
      {
        name: `camera_${config.cameras.length + 1}`,
        width: null,
        height: null,
        fps: null,
        type: "generic" as const,
        jpeg_quality: null,
        module_slug: null,
      },
    ];
    onChange({ ...config, cameras, camera_preset: "custom", model_template: null });
  }

  // Group arm platforms by tier
  const hobbyArms = ARM_PLATFORMS.filter(
    (p) => ARM_PLATFORM_INFO[p]?.price_tier === "hobby",
  );
  const researchArms = ARM_PLATFORMS.filter(
    (p) => ARM_PLATFORM_INFO[p]?.price_tier === "research",
  );
  const industrialArms = ARM_PLATFORMS.filter(
    (p) => ARM_PLATFORM_INFO[p]?.price_tier === "industrial",
  );

  const availablePresets = value
    ? filterPresets(value.robot_type)
    : SINGLE_ARM_PRESETS;

  const showDetails = hasConfig || showManual;

  const activeSavedConfigs = savedConfigs?.filter((c) => c.is_active) ?? [];

  return (
    <div className="space-y-3">
      <div className="flex gap-4">
        {/* Left: Template grid */}
        <div className={cn("shrink-0", showDetails ? "w-[240px]" : "w-full")}>
          {/* Saved Configs section */}
          {activeSavedConfigs.length > 0 && (
            <div className="mb-3">
              <label className="text-sm font-medium">Your Presets</label>
              <p className="text-xs text-muted-foreground mb-2">
                Previously saved configurations.
              </p>
              <div
                className={cn(
                  "grid gap-1.5",
                  showDetails ? "grid-cols-1" : "grid-cols-2",
                )}
              >
                {activeSavedConfigs.map((sc) => {
                  const isEditing = editingPresetId === sc.id;
                  const rcConfig = sc.config;

                  return (
                    <div
                      key={sc.id}
                      className={cn(
                        "group relative rounded-lg border transition-colors cursor-pointer",
                        showDetails ? "px-2.5 py-2" : "p-3",
                        loadedPresetId === sc.id
                          ? "border-highlight bg-highlight/5"
                          : "border-dashed border-border hover:border-foreground/20 hover:bg-muted/50",
                      )}
                      onClick={() => !isEditing && handleSavedConfigSelect(sc.config, sc.id)}
                    >
                      {isEditing ? (
                        <div className="space-y-1.5">
                          <Input
                            value={editPresetName}
                            onChange={(e) => setEditPresetName(e.target.value)}
                            className="h-7 text-xs"
                            autoFocus
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                updateConfig.mutate(
                                  { id: sc.id, payload: { name: editPresetName, description: editPresetDesc || null } },
                                  { onSuccess: () => setEditingPresetId(null) }
                                );
                              }
                              if (e.key === "Escape") setEditingPresetId(null);
                            }}
                          />
                          <Input
                            value={editPresetDesc}
                            onChange={(e) => setEditPresetDesc(e.target.value)}
                            placeholder="Description (optional)"
                            className="h-7 text-xs"
                          />
                          <div className="flex gap-1">
                            <Button
                              type="button" size="sm" variant="ghost" className="h-6 text-xs"
                              onClick={() => {
                                updateConfig.mutate(
                                  { id: sc.id, payload: { name: editPresetName, description: editPresetDesc || null } },
                                  { onSuccess: () => { setEditingPresetId(null); toast.success("Preset updated"); } }
                                );
                              }}
                            >Save</Button>
                            <Button type="button" size="sm" variant="ghost" className="h-6 text-xs" onClick={() => setEditingPresetId(null)}>Cancel</Button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <div className="w-full text-left">
                            <div className="flex items-center gap-2 justify-between">
                              <p className={cn("font-medium truncate", showDetails ? "text-xs" : "text-sm")}>
                                {sc.name}
                              </p>
                            </div>
                            <div className="flex items-center gap-1 mt-1 flex-wrap">
                              <Badge variant="inline" className="text-[10px]">
                                {ROBOT_TYPE_LABELS[rcConfig.robot_type as RobotType] ?? rcConfig.robot_type}
                              </Badge>
                              {rcConfig.arm_platform && (
                                <Badge variant="inline" className="text-[10px]">
                                  {ARM_PLATFORM_LABELS[rcConfig.arm_platform as ArmPlatform] ?? rcConfig.arm_platform}
                                </Badge>
                              )}
                              <span className="text-[10px] text-muted-foreground">
                                {rcConfig.cameras?.length ?? 0} cam
                              </span>
                            </div>
                            {!showDetails && sc.description && (
                              <p className="text-xs text-muted-foreground mt-1 line-clamp-1">{sc.description}</p>
                            )}
                          </div>

                          <div className="absolute right-1 top-1 hidden group-hover:flex items-center gap-0.5">
                            <Button
                              type="button" variant="ghost" size="sm" className="h-5 w-5 p-0"
                              onClick={(e) => {
                                e.stopPropagation();
                                setEditingPresetId(sc.id);
                                setEditPresetName(sc.name);
                                setEditPresetDesc(sc.description ?? "");
                              }}
                            >
                              <Pencil className="size-3" />
                            </Button>
                            {hasConfig && (
                              <Button
                                type="button" variant="ghost" size="sm" className="h-5 w-5 p-0"
                                title="Overwrite with current config"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  updateConfig.mutate(
                                    { id: sc.id, payload: { config: value! } },
                                    { onSuccess: () => toast.success(`"${sc.name}" updated with current config`) }
                                  );
                                }}
                              >
                                <RefreshCw className="size-3" />
                              </Button>
                            )}
                            {deletingId === sc.id ? (
                              <>
                                <Button type="button" variant="ghost" size="sm" className="h-5 w-5 p-0 text-destructive" onClick={() => handleDeleteSavedConfig(sc.id)}>
                                  <Trash2 className="size-3" />
                                </Button>
                                <Button type="button" variant="ghost" size="sm" className="h-5 w-5 p-0" onClick={() => setDeletingId(null)}>
                                  <X className="size-3" />
                                </Button>
                              </>
                            ) : (
                              <Button type="button" variant="ghost" size="sm" className="h-5 w-5 p-0 hover:text-destructive" onClick={(e) => { e.stopPropagation(); setDeletingId(sc.id); }}>
                                <Trash2 className="size-3" />
                              </Button>
                            )}
                          </div>
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <label className="text-sm font-medium">Model Templates</label>
          <p className="text-xs text-muted-foreground mb-2">
            Select a preset or customize manually.
          </p>
          <div
            className={cn(
              "grid gap-1.5",
              showDetails ? "grid-cols-1" : "grid-cols-2",
            )}
          >
            {MODEL_TEMPLATES.map((t) => (
              <ModelTemplateCard
                key={t}
                template={t}
                selected={value?.model_template === t}
                onClick={() => handleTemplateSelect(t)}
                compact={showDetails}
              />
            ))}
          </div>

          {!showDetails && (
            <button
              type="button"
              className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors mt-2"
              onClick={() => {
                setShowManual(true);
                ensureConfig();
              }}
            >
              <ChevronDown className="size-3" />
              Or customize manually
            </button>
          )}
        </div>

        {/* Right: Config details */}
        {showDetails && (
          <div className="flex-1 min-w-0 space-y-3 border-l border-border pl-4">
            {/* Robot Type + Arm Platform */}
            <div className="space-y-1">
              <label className="text-xs font-medium">Robot Type</label>
              <Select
                value={value?.robot_type ?? "single_arm"}
                onValueChange={(v) => handleRobotTypeChange(v as RobotType)}
              >
                <SelectTrigger className="h-8 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {ROBOT_TYPES.map((rt) => (
                    <SelectItem key={rt} value={rt}>
                      {ROBOT_TYPE_LABELS[rt]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1">
              <label className="text-xs font-medium">
                Arm Platform{" "}
                <span className="text-muted-foreground font-normal">
                  (optional)
                </span>
              </label>
              <Select
                value={value?.arm_platform ?? "none"}
                onValueChange={(v) =>
                  handleArmPlatformChange(v as ArmPlatform | "none")
                }
              >
                <SelectTrigger className="h-8 text-xs">
                  <SelectValue placeholder="Not specified" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">Not specified</SelectItem>
                  <SelectGroup>
                    <SelectLabel>Research</SelectLabel>
                    {researchArms.map((p) => (
                      <SelectItem key={p} value={p}>
                        {ARM_PLATFORM_LABELS[p]}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                  <SelectGroup>
                    <SelectLabel>Industrial</SelectLabel>
                    {industrialArms.map((p) => (
                      <SelectItem key={p} value={p}>
                        {ARM_PLATFORM_LABELS[p]}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                  <SelectGroup>
                    <SelectLabel>Hobby</SelectLabel>
                    {hobbyArms.map((p) => (
                      <SelectItem key={p} value={p}>
                        {ARM_PLATFORM_LABELS[p]}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                  <SelectItem value="custom">Custom</SelectItem>
                </SelectContent>
              </Select>
              {value?.arm_platform === "custom" && (
                <div className="space-y-1">
                  <label className="text-xs font-medium">Custom Arm Name</label>
                  <Input
                    value={value?.custom_arm_name ?? ""}
                    placeholder="e.g., My Custom 7-DOF Arm"
                    onChange={(e) => {
                      const config = ensureConfig();
                      onChange({ ...config, custom_arm_name: e.target.value || null });
                    }}
                    className="h-8 text-xs"
                  />
                </div>
              )}
              {value?.arm_platform === "custom" && (
                <div className="space-y-1">
                  <label className="text-xs font-medium">DOF</label>
                  <Input
                    type="number"
                    value={value?.arm_dof ?? ""}
                    placeholder="e.g., 7"
                    onChange={(e) => {
                      const config = ensureConfig();
                      onChange({ ...config, arm_dof: e.target.value ? parseInt(e.target.value) || null : null });
                    }}
                    className="h-8 text-xs"
                  />
                </div>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <label className="text-xs font-medium">Camera Preset</label>
                <Select
                  value={value?.camera_preset ?? "single_wrist_top"}
                  onValueChange={(v) =>
                    handleCameraPresetChange(v as CameraPreset)
                  }
                >
                  <SelectTrigger className="h-8 text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {availablePresets.map((cp) => (
                      <SelectItem key={cp} value={cp}>
                        {CAMERA_PRESET_LABELS[cp]}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1">
                <label className="text-xs font-medium">
                  Training Target{" "}
                  <span className="text-muted-foreground font-normal">
                    (optional)
                  </span>
                </label>
                <Select
                  value={value?.training_target ?? "none"}
                  onValueChange={(v) =>
                    handleTrainingTargetChange(v as TrainingTarget | "none")
                  }
                >
                  <SelectTrigger className="h-8 text-xs">
                    <SelectValue placeholder="Not specified" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">Not specified</SelectItem>
                    {TRAINING_TARGETS.map((tt) => (
                      <SelectItem key={tt} value={tt}>
                        {TRAINING_TARGET_LABELS[tt]}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>

            {/* Cameras list */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label className="text-xs font-medium">Cameras</label>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-6 text-xs"
                  onClick={handleCameraAdd}
                >
                  <Plus className="size-3" />
                  Add Camera
                </Button>
              </div>
              {value && value.cameras.length > 0 ? (
                <div className="space-y-1.5">
                  {value.cameras.map((cam, i) => (
                    <CameraSpecRow
                      key={`${cam.name}-${i}`}
                      camera={cam}
                      onChange={(c) => handleCameraChange(i, c)}
                      onRemove={() => handleCameraRemove(i)}
                      cameraModules={cameraModules}
                    />
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  No cameras configured.
                </p>
              )}
            </div>

            {/* Save / Update actions */}
            <div className="space-y-2">
              {hasConfig && (
                <div className="flex items-center gap-2 flex-wrap">
                  {/* Update loaded preset */}
                  {loadedPresetId && (() => {
                    const loaded = activeSavedConfigs.find((c) => c.id === loadedPresetId);
                    return loaded ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="h-7 text-xs"
                        disabled={updateConfig.isPending}
                        onClick={() => {
                          updateConfig.mutate(
                            { id: loadedPresetId, payload: { config: value! } },
                            { onSuccess: () => toast.success(`"${loaded.name}" updated`) }
                          );
                        }}
                      >
                        <Save className="size-3" />
                        {updateConfig.isPending ? "Saving..." : `Update "${loaded.name}"`}
                      </Button>
                    ) : null;
                  })()}

                  {/* Save as new preset */}
                  {!showSaveInput && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="h-7 text-xs"
                      onClick={() => setShowSaveInput(true)}
                    >
                      <Plus className="size-3" />
                      Save as New Preset
                    </Button>
                  )}
                </div>
              )}

              {hasConfig && showSaveInput && (
                <div className="space-y-1.5 p-2 rounded-md border border-border bg-surface/50">
                  <Input
                    className="h-7 text-xs"
                    placeholder="Preset name..."
                    value={saveName}
                    onChange={(e) => setSaveName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") handleSaveAsPreset();
                      if (e.key === "Escape") { setShowSaveInput(false); setSaveName(""); setSaveDesc(""); }
                    }}
                    autoFocus
                  />
                  <Input
                    className="h-7 text-xs"
                    placeholder="Description (optional)"
                    value={saveDesc}
                    onChange={(e) => setSaveDesc(e.target.value)}
                  />
                  <div className="flex items-center gap-1.5">
                    <Button type="button" variant="ghost" size="sm" className="h-6 text-xs"
                      disabled={!saveName.trim() || createConfig.isPending}
                      onClick={handleSaveAsPreset}
                    >
                      {createConfig.isPending ? "Saving..." : "Save"}
                    </Button>
                    <Button type="button" variant="ghost" size="sm" className="h-6 text-xs"
                      onClick={() => { setShowSaveInput(false); setSaveName(""); setSaveDesc(""); }}
                    >
                      Cancel
                    </Button>
                  </div>
                </div>
              )}

              <button
                type="button"
                className="text-xs text-muted-foreground hover:text-foreground underline transition-colors"
                onClick={() => {
                  onChange(null);
                  setShowManual(false);
                  setLoadedPresetId(null);
                }}
              >
                Clear configuration
              </button>
            </div>
          </div>
        )}
      </div>

      <p className="text-[10px] text-muted-foreground">
        This configuration is metadata for data organization and training
        pipeline setup. It does not dynamically configure station hardware.
      </p>
    </div>
  );
}
