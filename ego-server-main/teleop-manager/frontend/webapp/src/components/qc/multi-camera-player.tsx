// Multi-camera video player for QC review.
// Loads only the primary camera by default; others load on demand.

import { useState, useEffect, useMemo, useRef, useImperativeHandle, forwardRef } from "react";
import { useCameraVideos, useLoadCamera, pickPrimaryCamera, type CameraVideo } from "@/lib/api/qc";
import { SyncVideoPlayer, type VideoPlayerHandle } from "@/components/video/sync-video-player";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Film, Loader2 } from "lucide-react";

export interface MultiCameraPlayerHandle {
  seekToTime: (seconds: number) => void;
}

interface MultiCameraPlayerProps {
  qcId: string;
  onTimeUpdate?: (time: number) => void;
}

export const MultiCameraPlayer = forwardRef<MultiCameraPlayerHandle, MultiCameraPlayerProps>(function MultiCameraPlayer({ qcId, onTimeUpdate }, ref) {
  const playerRef = useRef<VideoPlayerHandle>(null);

  useImperativeHandle(ref, () => ({
    seekToTime: (seconds: number) => playerRef.current?.seekToTime(seconds),
  }));
  // Single fetch: discover all cameras, presign none (backend returns url=null for unfiltered
  // cameras). We pass no cameras filter — the backend returns all names with url=null,
  // except we DO pass the primary camera so it gets presigned in the same request.
  // We need to know the primary first, but we can't without the list...
  // Solution: first call with no filter returns all cameras with ALL presigned (backwards compat).
  // Instead, we call without filter but rely on the query cache to be fast after first load.
  // Actually, let's just call without a filter on first load — backend presigns all (fast now
  // with asyncio.gather), then on subsequent views the cache is warm.

  const { data, isLoading } = useCameraVideos(qcId);
  const cameras = data?.cameras ?? [];

  // Reset loaded set when navigating to a new QC
  const [extraLoaded, setExtraLoaded] = useState<Set<string>>(new Set());
  useEffect(() => {
    setExtraLoaded(new Set());
  }, [qcId]);

  // Pick the primary camera from available names
  const primaryCamera = useMemo(
    () => pickPrimaryCamera(cameras.map((c) => c.name)),
    [cameras],
  );

  // Mutation to load additional cameras on demand
  const loadCamera = useLoadCamera();
  const [loadingCamera, setLoadingCamera] = useState<string | null>(null);

  function handleLoadCamera(name: string) {
    setLoadingCamera(name);
    loadCamera.mutate(
      { qcId, camera: name },
      {
        onSuccess: () => {
          setExtraLoaded((prev) => new Set([...prev, name]));
          setLoadingCamera(null);
        },
        onError: () => setLoadingCamera(null),
      },
    );
  }

  if (isLoading) {
    return (
      <div className="flex flex-col flex-1 items-center justify-center gap-3">
        <Skeleton className="w-full aspect-video rounded-lg" />
        <span className="text-xs text-muted-foreground">Loading videos...</span>
      </div>
    );
  }

  if (cameras.length === 0) {
    return (
      <div className="flex flex-col flex-1 items-center justify-center text-muted-foreground gap-2">
        <Film className="size-10 opacity-40" />
        <span className="text-sm">No camera videos available</span>
      </div>
    );
  }

  // Default: show only the primary camera. User can load others.
  const defaultVisible = primaryCamera ? [primaryCamera] : [cameras[0]!.name];
  const activeNames = new Set([...defaultVisible, ...extraLoaded]);

  // Videos with URLs that the user wants to see
  const readyVideos = cameras.filter(
    (c): c is CameraVideo & { url: string } => c.url !== null && activeNames.has(c.name),
  );
  // Cameras available but not yet shown
  const unloadedCameras = cameras.filter((c) => !activeNames.has(c.name));

  return (
    <div className="flex flex-col gap-2 flex-1 min-h-0">
      <SyncVideoPlayer
        ref={playerRef}
        videos={readyVideos.map((cam) => ({ name: cam.name, url: cam.url }))}
        defaultSpeed={10}
        autoPlay
        className="flex-1 min-h-0"
        onTimeUpdate={onTimeUpdate}
      />
      {unloadedCameras.length > 0 && (
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-[10px] uppercase tracking-wider text-muted-foreground">
            Load camera
          </span>
          {unloadedCameras.map((cam) => {
            const hasUrl = cam.url !== null;
            const isLoading = loadingCamera === cam.name;
            return (
              <Button
                key={cam.name}
                variant="outline"
                size="sm"
                className="h-6 text-[10px] px-2"
                disabled={isLoading}
                onClick={() => {
                  if (hasUrl) {
                    // URL already presigned, just add to visible set
                    setExtraLoaded((prev) => new Set([...prev, cam.name]));
                  } else {
                    handleLoadCamera(cam.name);
                  }
                }}
              >
                {isLoading && <Loader2 className="size-3 animate-spin mr-1" />}
                {cam.name}
              </Button>
            );
          })}
        </div>
      )}
    </div>
  );
});
