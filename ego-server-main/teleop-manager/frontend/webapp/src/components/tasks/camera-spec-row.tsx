import { useState } from "react";
import { ChevronDown, ChevronRight, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { CameraSpec, CameraType } from "@/lib/robot-config";
import type { CameraModule } from "@/lib/api/camera-modules";
import { cn } from "@/lib/utils";

interface CameraSpecRowProps {
  camera: CameraSpec;
  onChange: (camera: CameraSpec) => void;
  onRemove: () => void;
  cameraModules?: CameraModule[];
}

function formatSpec(camera: CameraSpec): string {
  const parts: string[] = [];
  if (camera.width != null && camera.height != null) {
    parts.push(`${camera.width}x${camera.height}`);
  }
  if (camera.fps != null) {
    parts.push(`${camera.fps}fps`);
  }
  return parts.length > 0 ? parts.join("@") : "unspecified";
}

export function CameraSpecRow({
  camera,
  onChange,
  onRemove,
  cameraModules,
}: CameraSpecRowProps) {
  const [expanded, setExpanded] = useState(false);

  function handleModuleChange(slug: string) {
    if (slug === "__manual__") {
      onChange({ ...camera, module_slug: null });
      return;
    }
    const mod = cameraModules?.find((m) => m.slug === slug);
    if (!mod) return;
    onChange({
      ...camera,
      module_slug: mod.slug,
      width: mod.default_width,
      height: mod.default_height,
      fps: mod.default_fps,
      type: mod.camera_type as CameraType,
      jpeg_quality: mod.default_jpeg_quality,
    });
  }

  return (
    <div className="rounded-md border border-border p-2">
      <div
        className="flex items-center justify-between gap-2 cursor-pointer"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center gap-1.5 text-sm hover:text-foreground transition-colors">
          {expanded ? (
            <ChevronDown className="size-3.5 text-muted-foreground" />
          ) : (
            <ChevronRight className="size-3.5 text-muted-foreground" />
          )}
          <span className="font-medium">{camera.name}</span>
        </div>
        <div className="flex items-center gap-2">
          {camera.module_slug && (
            <Badge variant="inline">
              {camera.module_slug}
            </Badge>
          )}
          <span className={cn("text-xs", camera.width != null ? "text-muted-foreground" : "text-muted-foreground/50 italic")}>
            {formatSpec(camera)}
          </span>
          <Badge variant="inline">{camera.type}</Badge>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-6"
            onClick={(e) => {
              e.stopPropagation();
              onRemove();
            }}
          >
            <X className="size-3" />
          </Button>
        </div>
      </div>

      {expanded && (
        <div className="mt-2 pl-5 space-y-2">
          {cameraModules && cameraModules.length > 0 && (
            <div className="space-y-1">
              <label className="text-[10px] text-muted-foreground">
                Hardware Module
              </label>
              <Select
                value={camera.module_slug ?? "__manual__"}
                onValueChange={handleModuleChange}
              >
                <SelectTrigger className="h-7 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__manual__">Generic / Manual</SelectItem>
                  {cameraModules.map((mod) => (
                    <SelectItem key={mod.slug} value={mod.slug}>
                      {mod.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          <div className="grid grid-cols-3 gap-2">
            <div className="space-y-1">
              <label className="text-[10px] text-muted-foreground">Name</label>
              <Input
                value={camera.name}
                onChange={(e) => onChange({ ...camera, name: e.target.value })}
                className="h-7 text-xs"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[10px] text-muted-foreground">Width</label>
              <Input
                type="number"
                value={camera.width ?? ""}
                placeholder="e.g. 640"
                onChange={(e) =>
                  onChange({ ...camera, width: e.target.value ? parseInt(e.target.value) || null : null })
                }
                className="h-7 text-xs"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[10px] text-muted-foreground">Height</label>
              <Input
                type="number"
                value={camera.height ?? ""}
                placeholder="e.g. 480"
                onChange={(e) =>
                  onChange({ ...camera, height: e.target.value ? parseInt(e.target.value) || null : null })
                }
                className="h-7 text-xs"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[10px] text-muted-foreground">FPS</label>
              <Input
                type="number"
                value={camera.fps ?? ""}
                placeholder="e.g. 30"
                onChange={(e) =>
                  onChange({ ...camera, fps: e.target.value ? parseInt(e.target.value) || null : null })
                }
                className="h-7 text-xs"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[10px] text-muted-foreground">Type</label>
              <Select
                value={camera.type}
                onValueChange={(v) =>
                  onChange({ ...camera, type: v as CameraType })
                }
              >
                <SelectTrigger className="h-7 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="generic">Generic</SelectItem>
                  <SelectItem value="usb">USB</SelectItem>
                  <SelectItem value="realsense">RealSense</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1">
              <label className="text-[10px] text-muted-foreground">
                JPEG Quality
              </label>
              <Input
                type="number"
                value={camera.jpeg_quality ?? ""}
                placeholder="e.g. 85"
                onChange={(e) =>
                  onChange({
                    ...camera,
                    jpeg_quality: e.target.value ? parseInt(e.target.value) || null : null,
                  })
                }
                className="h-7 text-xs"
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
