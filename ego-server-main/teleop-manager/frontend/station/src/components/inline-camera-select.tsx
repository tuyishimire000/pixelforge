/**
 * Compact camera-role dropdown for inline assignment in the task detail panel.
 *
 * Reads directly from useHardwareStore — no props needed for camera list or
 * assignments. Mirrors the same __none__ sentinel / "(in use)" / disabled
 * pattern used by CameraRoleRow on the Settings page.
 */

import { useMemo } from "react";
import { useHardwareStore } from "@/stores/hardwareStore";
import { getActiveCameraRoles } from "@/lib/tauri";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tooltip, TooltipTrigger, TooltipContent } from "@/components/ui/tooltip";
import { AlertTriangle } from "lucide-react";

interface InlineCameraSelectProps {
  role: string;
  /** Active camera roles for the current context (task or defaults). */
  activeRoles?: string[];
  disabled?: boolean;
  disabledReason?: string;
}

export function InlineCameraSelect({
  role,
  activeRoles,
  disabled,
  disabledReason,
}: InlineCameraSelectProps) {
  const profile = useHardwareStore((s) => s.profile);
  const hotplugWarnings = useHardwareStore((s) => s.hotplugWarnings);
  const setCameraAssignment = useHardwareStore((s) => s.setCameraAssignment);

  const cameras = profile?.cameras ?? [];
  const assignments = profile?.camera_assignments ?? {};
  const assignedDeviceId = assignments[role] ?? null;

  // Only consider assignments for active roles when determining "in use".
  // Without this, cameras assigned to inactive/stale roles appear unavailable.
  const effectiveRoles = useMemo(
    () => activeRoles ?? getActiveCameraRoles(profile?.inferred_robot_type ?? null, null),
    [activeRoles, profile?.inferred_robot_type],
  );

  const assignedDeviceIds = useMemo(
    () =>
      new Set(
        Object.entries(assignments)
          .filter(([r, deviceId]) => deviceId && effectiveRoles.includes(r))
          .map(([, deviceId]) => deviceId),
      ),
    [assignments, effectiveRoles],
  );

  const handleChange = (value: string) => {
    if (value === "__none__") {
      if (assignedDeviceId) {
        void setCameraAssignment(assignedDeviceId, null);
      }
    } else {
      void setCameraAssignment(value, role);
    }
  };

  const hotplugWarning = hotplugWarnings[role];

  const select = (
    <Select
      value={assignedDeviceId ?? "__none__"}
      onValueChange={handleChange}
      disabled={disabled}
    >
      <SelectTrigger className="h-7 text-[11px] w-full">
        <SelectValue placeholder="Select camera..." />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="__none__" className="text-[11px]">
          <span className="text-muted-foreground">-- Not assigned --</span>
        </SelectItem>
        {cameras.map((cam) => {
          const isUsedElsewhere =
            assignedDeviceIds.has(cam.device_id) &&
            cam.device_id !== assignedDeviceId;
          return (
            <SelectItem
              key={cam.device_id}
              value={cam.device_id}
              disabled={isUsedElsewhere}
              className="text-[11px]"
            >
              {cam.name}
              {isUsedElsewhere ? " (in use)" : ""}
            </SelectItem>
          );
        })}
      </SelectContent>
    </Select>
  );

  return (
    <div className="space-y-1">
      {disabled && disabledReason ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <div>{select}</div>
          </TooltipTrigger>
          <TooltipContent side="bottom" className="text-xs">
            {disabledReason}
          </TooltipContent>
        </Tooltip>
      ) : (
        select
      )}
      {hotplugWarning && (
        <div className="flex items-center gap-1 text-[10px] text-amber-500">
          <AlertTriangle className="size-2.5 shrink-0" />
          <span className="truncate">{hotplugWarning}</span>
        </div>
      )}
    </div>
  );
}
