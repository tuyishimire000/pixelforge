/**
 * Shared camera preview thumbnail — V4L2 live preview per camera role.
 *
 * Handles start/stop of V4L2 preview via Tauri commands, pull-based
 * frame loop via PREVIEW_UPDATE events, error handling with auto-retry
 * on EBUSY, and loading/live/error states.
 *
 * Performance: A module-scoped frame coordinator ensures that ALL mounted
 * thumbnails share ONE Tauri event listener and ONE getPreviewFrames()
 * IPC call per animation frame, regardless of how many cameras are
 * previewing. Each instance subscribes by devicePath and receives only
 * its frame via a direct callback that sets img.src.
 */

import { useEffect, useRef, useState, useCallback } from "react";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { useHardwareStore } from "@/stores/hardwareStore";
import { commands, EVENTS } from "@/lib/tauri";
import { AlertCircle, Loader2, RefreshCw } from "lucide-react";

// ---------------------------------------------------------------------------
// Shared frame coordinator (module singleton)
// ---------------------------------------------------------------------------
// Without this, N camera thumbnails each independently listen for the same
// PREVIEW_UPDATE event and each call getPreviewFrames() — resulting in N
// redundant IPC round-trips per frame. With 3 cameras that's 3x the work.
//
// Flow: Rust event → IPC pull (deduped) → buffer latest frame per camera →
// rAF flush → img.src. The rAF flush guarantees all img.src writes are
// vsync-aligned, preventing off-frame paints that cause scroll jank.

type FrameCallback = (image: string) => void;

const _subs = new Map<string, Set<FrameCallback>>();
/** Latest frame per camera, waiting to be flushed on next rAF. */
const _buffered = new Map<string, string>();
let _unlisten: UnlistenFn | null = null;
let _fetchPending = false;
let _flushId = 0;
let _listenerPromise: Promise<void> | null = null;

/** Deliver buffered frames inside rAF for vsync-aligned img.src updates. */
function _flush() {
  _flushId = 0;
  for (const [camera, image] of _buffered) {
    const cbs = _subs.get(camera);
    if (cbs) for (const cb of cbs) cb(image);
  }
  _buffered.clear();
}

function _scheduleFlush() {
  if (!_flushId) _flushId = requestAnimationFrame(_flush);
}

/** Pull latest frames from Rust, buffer, and schedule vsync-aligned delivery. */
function _pull() {
  if (_fetchPending || _subs.size === 0) return;
  _fetchPending = true;
  commands.getPreviewFrames().then((frames) => {
    for (const frame of frames) {
      _buffered.set(frame.camera, frame.image);
    }
    _scheduleFlush();
  }).catch((err) => {
    if (err) console.warn("Preview frame fetch failed:", err);
  }).finally(() => {
    _fetchPending = false;
  });
}

function _ensureListener() {
  if (_listenerPromise) return;
  _listenerPromise = listen(EVENTS.PREVIEW_UPDATE, _pull).then((fn) => {
    // Guard: if all subscribers left while we were registering, unlisten immediately
    if (_subs.size === 0) {
      fn();
      _listenerPromise = null;
    } else {
      _unlisten = fn;
    }
  });
}

function _maybeStopListener() {
  if (_subs.size > 0) return;
  if (_flushId) { cancelAnimationFrame(_flushId); _flushId = 0; }
  _fetchPending = false;
  _buffered.clear();
  if (_unlisten) { _unlisten(); _unlisten = null; }
  _listenerPromise = null;
}

/** Request an immediate frame pull (used by fallback polls). */
function requestPull() {
  _pull();
}

/** Subscribe to receive frames for a specific device path. Returns unsubscribe fn. */
function subscribeFrames(devicePath: string, cb: FrameCallback): () => void {
  let set = _subs.get(devicePath);
  if (!set) {
    set = new Set();
    _subs.set(devicePath, set);
  }
  set.add(cb);
  _ensureListener();
  // Trigger an immediate pull so first frame arrives without waiting for Rust event
  requestPull();
  return () => {
    set!.delete(cb);
    if (set!.size === 0) _subs.delete(devicePath);
    _maybeStopListener();
  };
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function CameraPreviewThumbnail({
  devicePath,
  role,
}: {
  devicePath: string | null;
  role: string;
}) {
  const imgRef = useRef<HTMLImageElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [hasFrame, setHasFrame] = useState(false);
  const [loading, setLoading] = useState(false);
  const [retryCount, setRetryCount] = useState(0);
  const generationRef = useRef(0);
  const hasFrameRef = useRef(false);
  const loadingRef = useRef(false);
  const retryCountRef = useRef(0);
  const retryTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Gates frame delivery: true only after the old stop completed and
  // startCameraPreview IPC was sent. Prevents stale cached frames from
  // being shown during the async gap between subscribe and start.
  const previewStartedRef = useRef(false);
  // Tracks the in-flight stopCameraPreview promise from the previous effect
  // cycle's cleanup. The next cycle awaits it before starting, preventing the
  // race where a late-arriving stop kills the newly started preview thread.
  const stopPromiseRef = useRef<Promise<void>>(Promise.resolve());

  // scan_hardware kills all preview threads on the Rust side and needs
  // exclusive V4L2 access for grab tests. Including `scanning` in the
  // useEffect deps means: (1) the cleanup fires when a scan starts
  // (stops the preview from the frontend side), (2) the effect re-run
  // when the scan finishes (restarts the preview). Without this, the
  // useEffect only depends on devicePath which doesn't change across
  // scans, so previews would stay dead after any rescan.
  const scanning = useHardwareStore((s) => s.scanning);

  // Track whether the camera's V4L2 device actually exists on the system.
  // When a camera is unplugged, refresh_hardware_state marks grab_test_passed
  // = false. Including this in the effect deps means: (1) cleanup fires on
  // disconnect (stops the dead preview), (2) effect re-runs on reconnect
  // (restarts the preview once scanSingleCamera marks it true again).
  const cameraAvailable = useHardwareStore((s) => {
    if (!devicePath) return false;
    const cam = s.profile?.cameras.find((c) => c.device_path === devicePath);
    return cam?.grab_test_passed ?? true; // default true for cameras not yet in profile
  });

  // Stable callback — uses retryCountRef (mutated synchronously) instead of
  // retryCount state to avoid a stale-closure bug where the recursive
  // setTimeout always captured retryCount===0, causing infinite EBUSY retries.
  const startPreview = useCallback(
    async (path: string, gen: number) => {
      setError(null);
      hasFrameRef.current = false;
      setHasFrame(false);
      loadingRef.current = true;
      setLoading(true);

      try {
        await commands.startCameraPreview(path);
      } catch (err) {
        if (generationRef.current !== gen) return; // Stale
        const msg =
          typeof err === "object" && err !== null && "message" in err
            ? (err as { message: string }).message
            : String(err);

        // Auto-retry on EBUSY with exponential backoff.
        // On cold boot, V4L2/RealSense devices may not be ready for several
        // seconds while the kernel initializes USB. Retry up to 3 times
        // (1s, 2s, 4s) before showing the error with a manual retry button.
        const MAX_AUTO_RETRIES = 3;
        if (
          retryCountRef.current < MAX_AUTO_RETRIES &&
          (msg.includes("busy") || msg.includes("EBUSY"))
        ) {
          const delay = 1000 * (2 ** retryCountRef.current); // 1s, 2s, 4s
          retryCountRef.current += 1;
          setRetryCount(retryCountRef.current);
          retryTimeoutRef.current = setTimeout(() => {
            retryTimeoutRef.current = null;
            if (generationRef.current === gen) {
              startPreview(path, gen);
            }
          }, delay);
          return;
        }

        setError(msg);
        loadingRef.current = false;
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (!devicePath) {
      setError(null);
      hasFrameRef.current = false;
      setHasFrame(false);
      loadingRef.current = false;
      setLoading(false);
      retryCountRef.current = 0;
      setRetryCount(0);
      return;
    }

    // While scanning, don't start previews — scan_hardware needs exclusive
    // V4L2 access for grab tests. The effect will re-run when scanning
    // flips back to false, restarting the preview automatically.
    if (scanning) {
      setError(null);
      hasFrameRef.current = false;
      setHasFrame(false);
      loadingRef.current = false;
      setLoading(false);
      return;
    }

    // Camera unplugged — don't attempt preview on a dead device path.
    // The effect will re-run when grab_test_passed flips back to true
    // (after scanSingleCamera on reconnect), restarting automatically.
    if (!cameraAvailable) {
      setError(null);
      hasFrameRef.current = false;
      setHasFrame(false);
      loadingRef.current = false;
      setLoading(false);
      return;
    }

    const gen = ++generationRef.current;
    let errorUnlisten: UnlistenFn | null = null;
    let cancelled = false;

    retryCountRef.current = 0;
    setRetryCount(0);
    previewStartedRef.current = false;

    // Subscribe to the shared frame coordinator — one IPC call serves all thumbnails.
    const frameCallback = (image: string) => {
      if (cancelled || generationRef.current !== gen || !previewStartedRef.current) return;
      if (imgRef.current) {
        imgRef.current.src = image;
        if (!hasFrameRef.current) {
          hasFrameRef.current = true;
          setHasFrame(true);
        }
        if (loadingRef.current) {
          loadingRef.current = false;
          setLoading(false);
        }
      }
    };

    const unsubFrames = subscribeFrames(devicePath, frameCallback);

    // Listen for per-device errors
    const errorEventName = `${EVENTS.CAMERA_PREVIEW_ERROR_PREFIX}${devicePath}`;
    listen<{ error: string }>(errorEventName, (event) => {
      if (!cancelled && generationRef.current === gen) {
        setError(event.payload.error);
        setLoading(false);
      }
    }).then((fn) => {
      if (cancelled) fn();
      else errorUnlisten = fn;
    });

    // Await the pending stop from the previous effect cycle's cleanup before
    // starting. This prevents a race where a late-arriving stopCameraPreview
    // removes the newly inserted preview thread from the Rust HashMap.
    const waitAndStart = async () => {
      await stopPromiseRef.current;
      if (cancelled || generationRef.current !== gen) return;
      // Allow frame delivery now — the old stop has completed and cleared
      // its cache entry, so any frames from this point are from our thread.
      previewStartedRef.current = true;
      startPreview(devicePath, gen);
    };
    waitAndStart();

    // Fallback poll: if the event listener registration races with the
    // first few Rust emissions, this ensures we still pick up frames.
    // Routes through the shared coordinator so no extra IPC calls are made.
    const pollId = setInterval(() => {
      if (cancelled || generationRef.current !== gen) return;
      if (hasFrameRef.current) {
        clearInterval(pollId);
        return;
      }
      requestPull();
    }, 200);

    return () => {
      cancelled = true;
      clearInterval(pollId);
      if (retryTimeoutRef.current) {
        clearTimeout(retryTimeoutRef.current);
        retryTimeoutRef.current = null;
      }
      unsubFrames();
      errorUnlisten?.();
      // Store the stop promise so the next effect cycle can await it,
      // guaranteeing the V4L2 device is fully released before re-opening.
      stopPromiseRef.current = commands.stopCameraPreview(devicePath).catch(() => {});
    };
  }, [devicePath, scanning, cameraAvailable, startPreview]);

  const handleRetry = useCallback(async () => {
    if (!devicePath) return;
    retryCountRef.current += 1;
    setRetryCount(retryCountRef.current);
    // Stop old preview, wait for release, then restart
    await commands.stopCameraPreview(devicePath).catch(() => {});
    await new Promise((r) => setTimeout(r, 300));
    startPreview(devicePath, generationRef.current);
  }, [devicePath, startPreview]);

  if (!devicePath) {
    return (
      <div className="flex items-center justify-center aspect-video rounded-lg bg-muted border border-border">
        <span className="text-[12px] text-muted-foreground">
          No camera assigned
        </span>
      </div>
    );
  }

  if (!cameraAvailable) {
    return (
      <div className="flex items-center justify-center aspect-video rounded-lg bg-muted border border-yellow-500/20">
        <span className="text-[11px] text-muted-foreground">
          Camera offline
        </span>
      </div>
    );
  }

  if (error) {
    const maxRetries = 3;
    return (
      <div className="flex items-center justify-center aspect-video rounded-lg bg-muted border border-border px-3">
        <div className="text-center space-y-1.5">
          <AlertCircle className="size-4 text-muted-foreground mx-auto" />
          <span className="text-[11px] text-muted-foreground block">{error}</span>
          {retryCount < maxRetries ? (
            <button
              type="button"
              onClick={handleRetry}
              className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
            >
              <RefreshCw className="size-3" />
              Retry
            </button>
          ) : (
            <span className="text-[10px] text-muted-foreground block">
              Camera unavailable. Try rescanning hardware.
            </span>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="relative aspect-video rounded-lg bg-muted border border-border overflow-hidden">
      {/* Always render <img> so imgRef.current is available for the frame
          callback to set .src — hiding via CSS instead of conditional rendering
          prevents a deadlock where loading gates the img mount but the img
          is needed to transition out of loading. */}
      <img
        ref={imgRef}
        alt={`Preview for ${role}`}
        decoding="sync"
        className={`h-full w-full object-contain ${hasFrame ? "" : "hidden"}`}
        draggable={false}
      />
      {loading && !hasFrame && (
        <div className="absolute inset-0 flex items-center justify-center gap-1.5">
          <Loader2 className="size-3.5 animate-spin text-muted-foreground" />
          <span className="text-[11px] text-muted-foreground">Connecting...</span>
        </div>
      )}
      {hasFrame && (
        <span className="absolute top-1.5 left-1.5 rounded bg-emerald-500/80 px-1.5 py-0.5 text-[9px] font-medium text-white">
          Live
        </span>
      )}
    </div>
  );
}
