/**
 * Camera tile — camera-first layout showing live preview, role assignment
 * dropdown, and settings for a single physical camera.
 *
 * The operator sees what each camera shows, then picks the role it serves
 * (e.g. "Left Wrist Camera"). Roles already assigned to other cameras are
 * shown as disabled.
 */

import type { CameraInfo, CameraSettings } from "@/lib/tauri";
import { cameraRoleDisplayName } from "@/lib/tauri";
import { CameraPreviewThumbnail } from "@/components/camera-preview-thumbnail";
import { CameraSettingsPanel } from "./camera-settings-panel";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Alert, AlertDescription } from "@/components/ui/alert";

export function CameraRoleRow({
  camera,
  assignedRole,
  availableRoles,
  assignedRoles,
  cameraSettings,
  hotplugWarning,
  onRoleChange,
  onSaveSettings,
}: {
  camera: CameraInfo;
  assignedRole: string | null;
  availableRoles: string[];
  assignedRoles: Set<string>;
  cameraSettings: Record<string, CameraSettings>;
  hotplugWarning: string | undefined;
  onRoleChange: (deviceId: string, newRole: string | null) => void;
  onSaveSettings: (deviceId: string, settings: CameraSettings) => void;
}) {
  const handleChange = (value: string) => {
    if (value === "__none__") {
      onRoleChange(camera.device_id, null);
    } else {
      onRoleChange(camera.device_id, value);
    }
  };

  return (
    <div className="rounded-lg border border-border p-3 space-y-2">
      {/* Camera name + device path */}
      <div className="space-y-0.5">
        <label className="block text-[13px] font-medium truncate" title={camera.device_path}>
          {camera.name}
        </label>
        <span className="block text-[10px] text-muted-foreground font-mono truncate">
          {camera.device_path}{camera.serial ? ` · ${camera.serial}` : ""}
        </span>
      </div>

      {/* Preview — pass null when camera is disconnected to avoid opening a dead device path */}
      <CameraPreviewThumbnail
        devicePath={camera.grab_test_passed ? camera.device_path : null}
        role={assignedRole ?? camera.device_id}
      />

      {/* Disconnected indicator */}
      {!camera.grab_test_passed && (
        <Alert variant="error">
          <AlertDescription>Camera disconnected</AlertDescription>
        </Alert>
      )}

      {/* Hotplug warning */}
      {hotplugWarning && (
        <Alert variant="warning">
          <AlertDescription>{hotplugWarning}</AlertDescription>
        </Alert>
      )}

      {/* Role dropdown */}
      <Select value={assignedRole ?? "__none__"} onValueChange={handleChange}>
        <SelectTrigger size="sm" className="w-full text-[13px] bg-surface/50 backdrop-blur-[var(--glass-blur)] focus-visible:ring-highlight/25">
          <SelectValue placeholder="Assign role..." />
        </SelectTrigger>
        <SelectContent className="bg-card backdrop-blur-[var(--glass-blur)] border-border">
          <SelectItem value="__none__" className="text-[13px] text-muted-foreground">
            -- None --
          </SelectItem>
          {availableRoles.map((role) => {
            const isUsedElsewhere = assignedRoles.has(role) && role !== assignedRole;
            return (
              <SelectItem
                key={role}
                value={role}
                disabled={isUsedElsewhere}
                className="text-[13px]"
              >
                {cameraRoleDisplayName(role)}
                {isUsedElsewhere ? " (assigned)" : ""}
              </SelectItem>
            );
          })}
        </SelectContent>
      </Select>

      {/* Camera settings panel */}
      <CameraSettingsPanel
        deviceId={camera.device_id}
        camera={camera}
        savedSettings={cameraSettings[camera.device_id]}
        onSave={onSaveSettings}
      />
    </div>
  );
}
