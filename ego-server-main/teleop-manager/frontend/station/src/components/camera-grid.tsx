/**
 * Dynamic camera grid displaying feeds from all available cameras.
 *
 * Cameras are discovered from the doraStore (availableCameras from status
 * broadcast) merged with cameras that have sent frames (cameraStore).
 * Grid layout adapts based on camera count: 1 col for 1, 2 cols for 2-4,
 * 3 cols for 5+.
 *
 * Calls useCameraFrames() once to start the pull-based frame loop.
 * Individual CameraFeed components select their specific frame from
 * the camera store -- only the feed with a new frame re-renders.
 */

import { useMemo } from "react";
import { useShallow } from "zustand/react/shallow";
import { AlertTriangle } from "lucide-react";
import { useCameraFrames } from "@/hooks/useCameraFrames";
import { useCameraStore } from "@/stores/cameraStore";
import { useDoraStore } from "@/stores/doraStore";
import { CameraFeed } from "@/components/camera-feed";

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function CameraGrid() {
  // Start the pull-based camera frame loop (once for the entire grid)
  useCameraFrames();

  const frameKeys = useCameraStore(useShallow((s) => Object.keys(s.frames)));
  const availableCameras = useDoraStore(useShallow((s) => s.availableCameras));
  const expectedCameras = useDoraStore(useShallow((s) => s.expectedCameras));

  // Merge: prefer availableCameras (authoritative from server),
  // fall back to cameras we've seen frames from.
  // Sort alphabetically so grid order is deterministic — the Python
  // control_node dict insertion order depends on which camera starts first.
  const cameras = useMemo(() => {
    const list = availableCameras.length > 0 ? availableCameras : frameKeys;
    return [...list].sort();
  }, [availableCameras, frameKeys]);

  // Cameras that were expected but haven't produced any frames
  const missingCameras = expectedCameras.filter(
    (name) => !cameras.includes(name),
  );

  // Total slots: active cameras + missing placeholders
  const totalSlots = cameras.length + missingCameras.length;

  // Adaptive grid: 1 col for 1, 2 cols for 2-4, 3 cols for 5+
  const gridCols =
    totalSlots <= 1
      ? "grid-cols-1"
      : totalSlots <= 4
        ? "grid-cols-2"
        : "grid-cols-3";

  if (totalSlots === 0) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <div className="text-center">
          <div className="text-[14px] font-medium">No cameras detected</div>
          <div className="mt-1 text-[12px]">
            Waiting for camera frames...
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={`grid ${gridCols} gap-2`}>
      {cameras.map((cameraId) => (
        <div key={cameraId} className="aspect-video">
          <CameraFeed cameraId={cameraId} />
        </div>
      ))}
      {missingCameras.map((cameraId) => (
        <div
          key={`missing-${cameraId}`}
          className="aspect-video flex items-center justify-center rounded-md border border-dashed border-amber-500/40 bg-amber-500/5"
        >
          <div className="text-center px-4">
            <AlertTriangle className="mx-auto size-5 text-amber-500" />
            <div className="mt-1.5 text-[13px] font-medium text-amber-500">
              {cameraId}
            </div>
            <div className="mt-0.5 text-[11px] text-muted-foreground">
              Not producing frames — check Dataflow Logs
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
