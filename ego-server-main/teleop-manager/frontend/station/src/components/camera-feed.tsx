/**
 * Single camera feed component with ref-based img.src updates.
 *
 * Uses useRef<HTMLImageElement> to bypass React reconciliation for
 * high-frequency frame updates. The img.src is updated directly via
 * the ref, avoiding re-renders of the entire component tree.
 */

import { useEffect, useRef, useState } from "react";
import { useCameraStore } from "@/stores/cameraStore";
import { useDoraStore } from "@/stores/doraStore";

// ---------------------------------------------------------------------------
// Camera name formatting
// ---------------------------------------------------------------------------

function prettyCameraLabel(id: string): string {
  return id
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface CameraFeedProps {
  cameraId: string;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/** Stale threshold: camera frame older than 2 seconds. */
const STALE_THRESHOLD_MS = 2000;

export function CameraFeed({ cameraId }: CameraFeedProps) {
  const imgRef = useRef<HTMLImageElement>(null);
  const fpsRef = useRef<HTMLSpanElement>(null);
  const lastImageRef = useRef<string>("");
  const frame = useCameraStore((state) => state.frames[cameraId]);
  const lastFrameAt = useCameraStore((state) => state.lastFrameAt[cameraId]);
  const health = useDoraStore((state) => state.cameraHealth[cameraId]);
  const [isStale, setIsStale] = useState(false);

  // Direct img.src update via ref -- bypasses React reconciliation
  useEffect(() => {
    if (frame && imgRef.current && frame.image !== lastImageRef.current) {
      imgRef.current.src = frame.image;
      lastImageRef.current = frame.image;
    }
    if (frame && fpsRef.current) {
      fpsRef.current.textContent = `${frame.fps} fps`;
    }
  }, [frame]);

  // Stale detection: check every 500ms if last frame is >2s old
  useEffect(() => {
    if (!frame) {
      setIsStale(false);
      return;
    }
    const timer = setInterval(() => {
      if (lastFrameAt && Date.now() - lastFrameAt > STALE_THRESHOLD_MS) {
        setIsStale(true);
      } else {
        setIsStale(false);
      }
    }, 500);
    return () => clearInterval(timer);
  }, [frame, lastFrameAt]);

  const label = prettyCameraLabel(cameraId);

  return (
    <div className="relative aspect-video overflow-hidden rounded-xl bg-black dark:bg-black border border-border">
      <img
        ref={imgRef}
        alt={label}
        decoding="sync"
        className={`h-full w-full object-contain${frame ? "" : " hidden"}`}
        draggable={false}
      />
      {!frame && (
        <div className="flex h-full w-full items-center justify-center">
          <div className="text-center text-neutral-400 max-w-[90%]">
            <div className="mb-1 font-mono text-[28px] font-light">--</div>
            <div className="text-[12px]">{label}</div>
            <div className="mt-1 text-[12px] opacity-60">
              {health?.state === "dormant"
                ? "Camera Disconnected"
                : health?.state === "reconnecting"
                  ? `Reconnecting (attempt ${health.reconnect_attempt + 1})...`
                  : "No Signal"}
            </div>
            {health?.hint && (
              <div className="mt-2 rounded bg-amber-500/10 border border-amber-500/20 px-2 py-1.5 text-left">
                <div className="text-[11px] font-medium text-amber-400 mb-0.5">USB Bandwidth Issue</div>
                <div className="text-[10px] text-amber-300/80 whitespace-pre-line leading-relaxed">
                  {health.hint}
                </div>
              </div>
            )}
            {health?.error && !health?.hint && health.state !== "reconnecting" && (
              <div className="mt-2 text-[10px] text-red-400/80">{health.error}</div>
            )}
          </div>
        </div>
      )}

      {/* Camera label overlay (top-left) */}
      <div className="absolute left-2 top-2 rounded-lg bg-black/60 px-2 py-0.5 text-[12px] font-medium text-white backdrop-blur-sm">
        {label}
      </div>

      {/* FPS badge overlay (top-right) */}
      <span
        ref={fpsRef}
        className={`absolute right-2 top-2 rounded-lg bg-black/60 px-2 py-0.5 font-mono text-[12px] text-white backdrop-blur-sm${frame ? "" : " hidden"}`}
      />

      {/* Camera health badges (bottom-center) */}
      {health?.state === "reconnecting" && frame && (
        <div className="absolute inset-x-0 bottom-2 flex justify-center">
          <div className="rounded-lg bg-amber-500/90 px-2 py-0.5 text-[11px] font-medium text-black">
            Reconnecting (attempt {health.reconnect_attempt + 1})...
          </div>
        </div>
      )}
      {health?.state === "dormant" && frame && (
        <div className="absolute inset-x-0 bottom-2 flex justify-center">
          <div className="rounded-lg bg-red-500/90 px-2 py-0.5 text-[11px] font-medium text-white">
            Camera Disconnected
          </div>
        </div>
      )}
      {/* Stale frame warning (bottom-center) — only when camera is nominally streaming */}
      {isStale && health?.state !== "reconnecting" && health?.state !== "dormant" && (
        <div className="absolute inset-x-0 bottom-2 flex justify-center">
          <div className="rounded-lg bg-yellow-500/90 px-2 py-0.5 text-[11px] font-medium text-black">
            Stale frame
          </div>
        </div>
      )}
    </div>
  );
}
