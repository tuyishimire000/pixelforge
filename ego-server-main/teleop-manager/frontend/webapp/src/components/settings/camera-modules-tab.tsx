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
  useCameraModules,
  useCreateCameraModule,
  useUpdateCameraModule,
  useDeleteCameraModule,
  type CameraModule,
  type CameraModuleCreate,
  type CameraModuleUpdate,
} from "@/lib/api/camera-modules";

export function CameraModulesTab() {
  const { data: modules = [], isLoading } = useCameraModules();
  const createMutation = useCreateCameraModule();
  const updateMutation = useUpdateCameraModule();
  const deleteMutation = useDeleteCameraModule();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editing, setEditing] = useState<CameraModule | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<CameraModule | null>(null);

  // Form
  const [slug, setSlug] = useState("");
  const [cmName, setCmName] = useState("");
  const [manufacturer, setManufacturer] = useState("");
  const [cameraType, setCameraType] = useState("usb");
  const [defaultWidth, setDefaultWidth] = useState(640);
  const [defaultHeight, setDefaultHeight] = useState(480);
  const [defaultFps, setDefaultFps] = useState(30);
  const [defaultJpegQuality, setDefaultJpegQuality] = useState(85);
  const [cmDescription, setCmDescription] = useState("");

  function openCreate() {
    setEditing(null);
    setSlug(""); setCmName(""); setManufacturer(""); setCameraType("usb");
    setDefaultWidth(640); setDefaultHeight(480); setDefaultFps(30); setDefaultJpegQuality(85);
    setCmDescription("");
    setDialogOpen(true);
  }

  function openEdit(m: CameraModule) {
    setEditing(m);
    setSlug(m.slug); setCmName(m.name); setManufacturer(m.manufacturer); setCameraType(m.camera_type);
    setDefaultWidth(m.default_width); setDefaultHeight(m.default_height); setDefaultFps(m.default_fps);
    setDefaultJpegQuality(m.default_jpeg_quality); setCmDescription(m.description ?? "");
    setDialogOpen(true);
  }

  function handleSave() {
    if (editing) {
      const data: CameraModuleUpdate = {
        name: cmName, manufacturer, camera_type: cameraType,
        default_width: defaultWidth, default_height: defaultHeight,
        default_fps: defaultFps, default_jpeg_quality: defaultJpegQuality,
        description: cmDescription || null,
      };
      updateMutation.mutate({ id: editing.id, data }, {
        onSuccess: () => { toast.success("Camera module updated"); setDialogOpen(false); },
        onError: (e) => toast.error(e.message),
      });
    } else {
      const data: CameraModuleCreate = {
        slug, name: cmName, manufacturer, camera_type: cameraType,
        default_width: defaultWidth, default_height: defaultHeight,
        default_fps: defaultFps, default_jpeg_quality: defaultJpegQuality,
        description: cmDescription || null,
      };
      createMutation.mutate(data, {
        onSuccess: () => { toast.success("Camera module created"); setDialogOpen(false); },
        onError: (e) => toast.error(e.message),
      });
    }
  }

  function handleDelete() {
    if (!deleteTarget) return;
    deleteMutation.mutate(deleteTarget.id, {
      onSuccess: () => { toast.success("Camera module deleted"); setDeleteTarget(null); },
      onError: (e) => toast.error(e.message),
    });
  }

  if (isLoading) return <div className="text-muted-foreground py-8 text-center">Loading camera modules...</div>;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">{modules.length} camera module{modules.length !== 1 ? "s" : ""}</p>
        <Button size="sm" onClick={openCreate}><Plus className="mr-1 size-4" /> Add Camera Module</Button>
      </div>

      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Name</TableHead>
            <TableHead>Slug</TableHead>
            <TableHead>Manufacturer</TableHead>
            <TableHead>Type</TableHead>
            <TableHead>Resolution</TableHead>
            <TableHead>FPS</TableHead>
            <TableHead>Quality</TableHead>
            <TableHead>Active</TableHead>
            <TableHead className="w-24">Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {modules.map((m) => (
            <TableRow key={m.id}>
              <TableCell className="font-medium">{m.name}</TableCell>
              <TableCell className="font-mono text-xs">{m.slug}</TableCell>
              <TableCell>{m.manufacturer}</TableCell>
              <TableCell><Badge >{m.camera_type}</Badge></TableCell>
              <TableCell>{m.default_width}\u00d7{m.default_height}</TableCell>
              <TableCell>{m.default_fps}</TableCell>
              <TableCell>{m.default_jpeg_quality}%</TableCell>
              <TableCell>{m.is_active ? <Badge >Active</Badge> : <Badge variant="chip">Inactive</Badge>}</TableCell>
              <TableCell>
                <div className="flex gap-1">
                  <Button variant="ghost" size="icon" onClick={() => openEdit(m)}><Pencil className="size-4" /></Button>
                  <Button variant="ghost" size="icon" onClick={() => setDeleteTarget(m)}><Trash2 className="size-4 text-destructive" /></Button>
                </div>
              </TableCell>
            </TableRow>
          ))}
          {modules.length === 0 && (
            <TableRow><TableCell colSpan={9} className="text-center text-muted-foreground py-8">No camera modules yet</TableCell></TableRow>
          )}
        </TableBody>
      </Table>

      {/* Create / Edit dialog */}
      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{editing ? "Edit Camera Module" : "New Camera Module"}</DialogTitle>
          </DialogHeader>
          <div className="grid gap-4">
            <div className="grid gap-1.5">
              <Label>Slug {editing && <span className="text-muted-foreground text-xs">(read-only)</span>}</Label>
              <Input value={slug} onChange={(e) => setSlug(e.target.value)} disabled={!!editing} placeholder="e.g. logitech-c920" />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="grid gap-1.5">
                <Label>Name</Label>
                <Input value={cmName} onChange={(e) => setCmName(e.target.value)} placeholder="Logitech C920" />
              </div>
              <div className="grid gap-1.5">
                <Label>Manufacturer</Label>
                <Input value={manufacturer} onChange={(e) => setManufacturer(e.target.value)} placeholder="Logitech" />
              </div>
            </div>
            <div className="grid gap-1.5">
              <Label>Camera Type</Label>
              <Select value={cameraType} onValueChange={setCameraType}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="usb">USB</SelectItem>
                  <SelectItem value="realsense">RealSense</SelectItem>
                  <SelectItem value="generic">Generic</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid grid-cols-3 gap-4">
              <div className="grid gap-1.5">
                <Label>Width</Label>
                <Input type="number" value={defaultWidth} onChange={(e) => setDefaultWidth(Number(e.target.value))} />
              </div>
              <div className="grid gap-1.5">
                <Label>Height</Label>
                <Input type="number" value={defaultHeight} onChange={(e) => setDefaultHeight(Number(e.target.value))} />
              </div>
              <div className="grid gap-1.5">
                <Label>FPS</Label>
                <Input type="number" value={defaultFps} onChange={(e) => setDefaultFps(Number(e.target.value))} />
              </div>
            </div>
            <div className="grid gap-1.5">
              <Label>JPEG Quality</Label>
              <Input type="number" value={defaultJpegQuality} onChange={(e) => setDefaultJpegQuality(Number(e.target.value))} min={1} max={100} />
            </div>
            <div className="grid gap-1.5">
              <Label>Description</Label>
              <Textarea value={cmDescription} onChange={(e) => setCmDescription(e.target.value)} rows={2} />
            </div>
          </div>
          <DialogFooter>
            <Button  onClick={() => setDialogOpen(false)}>Cancel</Button>
            <Button onClick={handleSave} disabled={!cmName.trim() || (!editing && !slug.trim()) || createMutation.isPending || updateMutation.isPending}>
              {editing ? "Save" : "Create"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete confirmation */}
      <AlertDialog open={!!deleteTarget} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete camera module "{deleteTarget?.name}"?</AlertDialogTitle>
            <AlertDialogDescription>This action cannot be undone.</AlertDialogDescription>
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
