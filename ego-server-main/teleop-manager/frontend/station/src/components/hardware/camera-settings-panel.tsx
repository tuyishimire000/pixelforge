/**
 * Expandable camera settings panel — resolution, FPS, exposure, white balance.
 * Extracted from hardware-setup.tsx.
 */

import { useEffect, useRef, useState, useCallback } from "react";
import type { CameraInfo, CameraSettings } from "@/lib/tauri";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Settings, ChevronDown, ChevronRight } from "lucide-react";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

export const COMMON_RESOLUTIONS = [
  { w: 640, h: 480, label: "640x480" },
  { w: 1280, h: 720, label: "1280x720" },
  { w: 1920, h: 1080, label: "1920x1080" },
];

export const FPS_OPTIONS = [15, 30, 60];

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function CameraSettingsPanel({
  deviceId,
  camera,
  savedSettings,
  onSave,
}: {
  deviceId: string;
  camera: CameraInfo;
  savedSettings: CameraSettings | undefined;
  onSave: (deviceId: string, settings: CameraSettings) => void;
}) {
  const [expanded, setExpanded] = useState(false);

  // Initialize from saved settings or defaults
  const defaultWidth = savedSettings?.width ?? Math.min(camera.max_width, 640);
  const defaultHeight = savedSettings?.height ?? Math.min(camera.max_height, 480);
  const defaultFps = savedSettings?.fps ?? Math.min(camera.max_fps, 30);

  const [width, setWidth] = useState(defaultWidth);
  const [height, setHeight] = useState(defaultHeight);
  const [fps, setFps] = useState(defaultFps);
  const [autoExposure, setAutoExposure] = useState(savedSettings?.auto_exposure ?? true);
  const [exposure, setExposure] = useState(savedSettings?.exposure ?? 0);
  const [autoWb, setAutoWb] = useState(savedSettings?.auto_white_balance ?? true);
  const [wb, setWb] = useState(savedSettings?.white_balance ?? 4500);

  // Debounce save
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const scheduleSettingsSave = useCallback(
    (overrides?: Partial<{
      w: number; h: number; f: number;
      ae: boolean; ex: number;
      awb: boolean; wbk: number;
    }>) => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(() => {
        const s: CameraSettings = {
          width: overrides?.w ?? width,
          height: overrides?.h ?? height,
          fps: overrides?.f ?? fps,
          auto_exposure: overrides?.ae ?? autoExposure,
          exposure: (overrides?.ae ?? autoExposure) ? null : (overrides?.ex ?? exposure),
          auto_white_balance: overrides?.awb ?? autoWb,
          white_balance: (overrides?.awb ?? autoWb) ? null : (overrides?.wbk ?? wb),
        };
        onSave(deviceId, s);
      }, 500);
    },
    [deviceId, width, height, fps, autoExposure, exposure, autoWb, wb, onSave],
  );

  // Filter resolutions to those <= camera max
  const availableResolutions = COMMON_RESOLUTIONS.filter(
    (r) => r.w <= camera.max_width && r.h <= camera.max_height,
  );
  // Add camera's native max if not already present
  if (!availableResolutions.some((r) => r.w === camera.max_width && r.h === camera.max_height)) {
    availableResolutions.push({
      w: camera.max_width,
      h: camera.max_height,
      label: `${camera.max_width}x${camera.max_height}`,
    });
  }

  // Filter FPS options
  const availableFps = FPS_OPTIONS.filter((f) => f <= camera.max_fps);
  if (!availableFps.includes(camera.max_fps) && camera.max_fps > 0) {
    availableFps.push(camera.max_fps);
  }

  const handleResolutionChange = (resLabel: string) => {
    const res = availableResolutions.find((r) => r.label === resLabel);
    if (res) {
      setWidth(res.w);
      setHeight(res.h);
      scheduleSettingsSave({ w: res.w, h: res.h });
    }
  };

  const handleFpsChange = (val: number) => {
    setFps(val);
    scheduleSettingsSave({ f: val });
  };

  const handleAutoExposureToggle = () => {
    const newVal = !autoExposure;
    setAutoExposure(newVal);
    scheduleSettingsSave({ ae: newVal });
  };

  const handleExposureChange = (val: number) => {
    setExposure(val);
    scheduleSettingsSave({ ex: val });
  };

  const handleAutoWbToggle = () => {
    const newVal = !autoWb;
    setAutoWb(newVal);
    scheduleSettingsSave({ awb: newVal });
  };

  const handleWbChange = (val: number) => {
    setWb(val);
    scheduleSettingsSave({ wbk: val });
  };

  // Cleanup debounce on unmount
  useEffect(() => {
    return () => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    };
  }, []);

  const currentResLabel = `${width}x${height}`;

  return (
    <div className="mt-1">
      <button
        type="button"
        className="flex items-center gap-1.5 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
        onClick={() => setExpanded(!expanded)}
      >
        <Settings className="size-3" />
        {expanded ? "Hide settings" : "Settings"}
        {expanded ? (
          <ChevronDown className="size-3" />
        ) : (
          <ChevronRight className="size-3" />
        )}
      </button>

      {expanded && (
        <div className="mt-2 rounded-lg border border-border bg-surface/50 p-3 space-y-3">
          {/* Resolution */}
          <div className="flex items-center gap-3">
            <label className="text-[11px] font-medium text-muted-foreground min-w-[90px]">
              Resolution
            </label>
            <Select value={currentResLabel} onValueChange={handleResolutionChange}>
              <SelectTrigger size="sm" className="flex-1 text-[12px] bg-surface/50 backdrop-blur-[var(--glass-blur)] focus-visible:ring-highlight/25">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="bg-card backdrop-blur-[var(--glass-blur)] border-border">
                {availableResolutions.map((r) => (
                  <SelectItem key={r.label} value={r.label} className="text-[12px]">
                    {r.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* FPS */}
          <div className="flex items-center gap-3">
            <label className="text-[11px] font-medium text-muted-foreground min-w-[90px]">
              FPS
            </label>
            <Select value={String(fps)} onValueChange={(v) => handleFpsChange(Number(v))}>
              <SelectTrigger size="sm" className="flex-1 text-[12px] bg-surface/50 backdrop-blur-[var(--glass-blur)] focus-visible:ring-highlight/25">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="bg-card backdrop-blur-[var(--glass-blur)] border-border">
                {availableFps.map((f) => (
                  <SelectItem key={f} value={String(f)} className="text-[12px]">
                    {f} fps
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Exposure */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label className="text-[11px] font-medium text-muted-foreground">
                Exposure
              </label>
              <button
                type="button"
                className={`rounded px-2 py-0.5 text-[10px] font-medium transition-colors ${
                  autoExposure
                    ? "bg-highlight/10 text-highlight"
                    : "bg-surface text-muted-foreground hover:bg-surface/80"
                }`}
                onClick={handleAutoExposureToggle}
              >
                {autoExposure ? "Auto" : "Manual"}
              </button>
            </div>
            {!autoExposure && (
              <div className="flex items-center gap-2">
                <input
                  type="range"
                  min={-10}
                  max={10}
                  step={1}
                  value={exposure}
                  onChange={(e) => handleExposureChange(Number(e.target.value))}
                  className="flex-1 h-1.5 accent-highlight"
                />
                <span className="text-[11px] text-muted-foreground min-w-[28px] text-right">
                  {exposure}
                </span>
              </div>
            )}
          </div>

          {/* White Balance */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label className="text-[11px] font-medium text-muted-foreground">
                White Balance
              </label>
              <button
                type="button"
                className={`rounded px-2 py-0.5 text-[10px] font-medium transition-colors ${
                  autoWb
                    ? "bg-highlight/10 text-highlight"
                    : "bg-surface text-muted-foreground hover:bg-surface/80"
                }`}
                onClick={handleAutoWbToggle}
              >
                {autoWb ? "Auto" : "Manual"}
              </button>
            </div>
            {!autoWb && (
              <div className="flex items-center gap-2">
                <input
                  type="range"
                  min={2000}
                  max={8000}
                  step={100}
                  value={wb}
                  onChange={(e) => handleWbChange(Number(e.target.value))}
                  className="flex-1 h-1.5 accent-highlight"
                />
                <span className="text-[11px] text-muted-foreground min-w-[40px] text-right">
                  {wb}K
                </span>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
