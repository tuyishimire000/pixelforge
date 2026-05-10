import { useState } from "react";
import { Plus, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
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
  useSavedRobotConfigs,
  useCreateSavedRobotConfig,
  useUpdateSavedRobotConfig,
  useDeleteSavedRobotConfig,
  type SavedRobotConfig,
  type SavedRobotConfigCreate,
} from "@/lib/api/saved-robot-configs";
import {
  ROBOT_TYPES,
  ARM_PLATFORMS,
  CAMERA_PRESETS,
  TRAINING_TARGETS,
  type RobotConfig,
  type RobotType,
  type ArmPlatform,
  type CameraPreset,
  type TrainingTarget,
} from "@/lib/robot-config";

const defaultRobotConfig: RobotConfig = {
  schema_version: 1,
  robot_type: "single_arm",
  arm_platform: "so100",
  camera_preset: "custom",
  cameras: [],
  training_target: null,
  model_template: null,
  arm_dof: 6,
  custom_arm_name: null,
};

export function RobotPresetsTab() {
  const { data: presets = [], isLoading } = useSavedRobotConfigs();
  const createMutation = useCreateSavedRobotConfig();
  const updateMutation = useUpdateSavedRobotConfig();
  const deleteMutation = useDeleteSavedRobotConfig();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editing, setEditing] = useState<SavedRobotConfig | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SavedRobotConfig | null>(null);

  // Form state
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [robotType, setRobotType] = useState<RobotType>("single_arm");
  const [armPlatform, setArmPlatform] = useState<ArmPlatform>("so100");
  const [armDof, setArmDof] = useState(6);
  const [cameraPreset, setCameraPreset] = useState<CameraPreset>("custom");
  const [trainingTarget, setTrainingTarget] = useState<TrainingTarget | "">("");

  function openCreate() {
    setEditing(null);
    setName("");
    setDescription("");
    setRobotType("single_arm");
    setArmPlatform("so100");
    setArmDof(6);
    setCameraPreset("custom");
    setTrainingTarget("");
    setDialogOpen(true);
  }

  function openEdit(preset: SavedRobotConfig) {
    setEditing(preset);
    setName(preset.name);
    setDescription(preset.description ?? "");
    setRobotType(preset.config.robot_type);
    setArmPlatform(preset.config.arm_platform ?? "so100");
    setArmDof(preset.config.arm_dof ?? 6);
    setCameraPreset(preset.config.camera_preset);
    setTrainingTarget(preset.config.training_target ?? "");
    setDialogOpen(true);
  }

  function handleSave() {
    const config: RobotConfig = {
      ...defaultRobotConfig,
      robot_type: robotType,
      arm_platform: armPlatform,
      arm_dof: armDof,
      camera_preset: cameraPreset,
      training_target: trainingTarget || null,
      cameras: editing?.config.cameras ?? [],
      model_template: editing?.config.model_template ?? null,
    };

    if (editing) {
      updateMutation.mutate(
        { id: editing.id, payload: { name, description: description || null, config } },
        {
          onSuccess: () => { toast.success("Preset updated"); setDialogOpen(false); },
          onError: (e) => toast.error(e.message),
        }
      );
    } else {
      const payload: SavedRobotConfigCreate = { name, description: description || null, config };
      createMutation.mutate(payload, {
        onSuccess: () => { toast.success("Preset created"); setDialogOpen(false); },
        onError: (e) => toast.error(e.message),
      });
    }
  }

  function handleDelete() {
    if (!deleteTarget) return;
    deleteMutation.mutate(deleteTarget.id, {
      onSuccess: () => { toast.success("Preset deleted"); setDeleteTarget(null); },
      onError: (e) => toast.error(e.message),
    });
  }

  if (isLoading) return <div className="text-muted-foreground py-8 text-center">Loading presets...</div>;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">{presets.length} robot config preset{presets.length !== 1 ? "s" : ""}</p>
        <Button size="sm" onClick={openCreate}><Plus className="mr-1 size-4" /> New Preset</Button>
      </div>

      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Name</TableHead>
            <TableHead>Description</TableHead>
            <TableHead>Robot Type</TableHead>
            <TableHead>Arm</TableHead>
            <TableHead>DOF</TableHead>
            <TableHead>Cameras</TableHead>
            <TableHead className="w-24">Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {presets.map((p) => (
            <TableRow key={p.id}>
              <TableCell className="font-medium">{p.name}</TableCell>
              <TableCell className="text-muted-foreground max-w-48 truncate">{p.description ?? "\u2014"}</TableCell>
              <TableCell><Badge >{p.config.robot_type}</Badge></TableCell>
              <TableCell>{p.config.arm_platform ?? "\u2014"}</TableCell>
              <TableCell>{p.config.arm_dof ?? "\u2014"}</TableCell>
              <TableCell>{p.config.cameras.length}</TableCell>
              <TableCell>
                <div className="flex gap-1">
                  <Button variant="ghost" size="icon" onClick={() => openEdit(p)}><Pencil className="size-4" /></Button>
                  <Button variant="ghost" size="icon" onClick={() => setDeleteTarget(p)}><Trash2 className="size-4 text-destructive" /></Button>
                </div>
              </TableCell>
            </TableRow>
          ))}
          {presets.length === 0 && (
            <TableRow><TableCell colSpan={7} className="text-center text-muted-foreground py-8">No presets yet</TableCell></TableRow>
          )}
        </TableBody>
      </Table>

      {/* Create / Edit dialog */}
      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{editing ? "Edit Preset" : "New Robot Preset"}</DialogTitle>
          </DialogHeader>
          <div className="grid gap-4">
            <div className="grid gap-1.5">
              <Label>Name</Label>
              <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. ALOHA Bimanual Standard" />
            </div>
            <div className="grid gap-1.5">
              <Label>Description</Label>
              <Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="grid gap-1.5">
                <Label>Robot Type</Label>
                <Select value={robotType} onValueChange={(v) => setRobotType(v as RobotType)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{ROBOT_TYPES.map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              <div className="grid gap-1.5">
                <Label>Arm Platform</Label>
                <Select value={armPlatform} onValueChange={(v) => setArmPlatform(v as ArmPlatform)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{ARM_PLATFORMS.map((a) => <SelectItem key={a} value={a}>{a}</SelectItem>)}</SelectContent>
                </Select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="grid gap-1.5">
                <Label>DOF</Label>
                <Input type="number" value={armDof} onChange={(e) => setArmDof(Number(e.target.value))} min={1} max={20} />
              </div>
              <div className="grid gap-1.5">
                <Label>Camera Preset</Label>
                <Select value={cameraPreset} onValueChange={(v) => setCameraPreset(v as CameraPreset)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{CAMERA_PRESETS.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}</SelectContent>
                </Select>
              </div>
            </div>
            <div className="grid gap-1.5">
              <Label>Training Target</Label>
              <Select value={trainingTarget} onValueChange={(v) => setTrainingTarget(v as TrainingTarget)}>
                <SelectTrigger><SelectValue placeholder="None" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="">None</SelectItem>
                  {TRAINING_TARGETS.map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button  onClick={() => setDialogOpen(false)}>Cancel</Button>
            <Button onClick={handleSave} disabled={!name.trim() || createMutation.isPending || updateMutation.isPending}>
              {editing ? "Save" : "Create"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete confirmation */}
      <AlertDialog open={!!deleteTarget} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete preset "{deleteTarget?.name}"?</AlertDialogTitle>
            <AlertDialogDescription>This action cannot be undone. Tasks using this preset will not be affected.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={handleDelete} className="bg-destructive text-destructive-foreground hover:bg-destructive/90">Delete</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
