"use client";

import { useEffect, useRef, useCallback, useState } from "react";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type WebViewerInstance = any;

interface RerunViewerProps {
  segmentId: string;
}

export default function RerunViewer({ segmentId }: RerunViewerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<WebViewerInstance | null>(null);
  const currentKeyRef = useRef<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<{
    phase: "wasm" | "rrd";
    loaded: number;
    total: number;
  } | null>(null);

  const cleanup = useCallback(() => {
    if (viewerRef.current) {
      viewerRef.current.stop();
      viewerRef.current = null;
    }
    currentKeyRef.current = null;
  }, []);

  useEffect(() => {
    if (!segmentId || !containerRef.current) {
      cleanup();
      return;
    }

    if (segmentId === currentKeyRef.current) return;

    let cancelled = false;
    setError(null);
    setProgress({ phase: "wasm", loaded: 0, total: 0 });

    async function loadViewer() {
      // 1. Presign the RRD URL
      const res = await fetch(
        `/api/presign?id=${encodeURIComponent(segmentId)}&asset=rrd`
      );
      const data = await res.json();
      if (cancelled || !containerRef.current) return;

      if (!data.url) {
        setError("Could not load 3D visualization");
        return;
      }

      // 2. Clean up previous instance
      cleanup();
      currentKeyRef.current = segmentId;

      // 3. Load viewer (WASM phase)
      const rerunPath = "/rerun/index.js";
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const mod: any = await import(/* webpackIgnore: true */ rerunPath);
      if (cancelled || !containerRef.current) return;

      const viewer: WebViewerInstance = new mod.WebViewer();
      viewerRef.current = viewer;

      // Start viewer with no data — we'll stream it via channel
      await viewer.start(null, containerRef.current, {
        width: "100%",
        height: "100%",
        hide_welcome_screen: true,
        base_url:
          "https://cdn.jsdelivr.net/npm/@rerun-io/web-viewer@0.26.2/",
      });
      if (cancelled) return;

      // Hide panels
      try {
        viewer.override_panel_state("blueprint", "hidden");
        viewer.override_panel_state("selection", "hidden");
        viewer.override_panel_state("time", "collapsed");
        viewer.toggle_panel_overrides(true);
      } catch {
        // older viewer versions may not support this
      }

      // 4. Stream RRD data with progress — send chunks as they arrive
      //    to avoid buffering the entire file in JS memory
      setProgress({ phase: "rrd", loaded: 0, total: 0 });

      const channel = viewer.open_channel("rrd-stream");

      const rrdRes = await fetch(data.url);
      if (!rrdRes.ok || !rrdRes.body) {
        setError("Failed to download 3D data");
        return;
      }

      const contentLength = parseInt(
        rrdRes.headers.get("content-length") || "0",
        10
      );
      const reader = rrdRes.body.getReader();
      let loaded = 0;

      while (true) {
        const { done, value } = await reader.read();
        if (cancelled) return;
        if (done) break;

        // Send each chunk immediately — no buffering
        channel.send_rrd(value);
        loaded += value.byteLength;
        setProgress({ phase: "rrd", loaded, total: contentLength });
      }

      channel.close();
      setProgress(null);
    }

    loadViewer().catch((err) => {
      if (!cancelled) {
        setError("Failed to load 3D viewer");
        console.error(err);
      }
    });

    return () => {
      cancelled = true;
      cleanup();
    };
  }, [segmentId, cleanup]);

  if (error) {
    return (
      <div className="w-full aspect-video bg-surface rounded-lg flex items-center justify-center">
        <p className="text-sm text-muted-foreground">{error}</p>
      </div>
    );
  }

  const progressLabel = progress
    ? progress.phase === "wasm"
      ? "Loading viewer..."
      : progress.total > 0
        ? `Downloading 3D data — ${Math.round((progress.loaded / progress.total) * 100)}%`
        : `Downloading 3D data — ${(progress.loaded / 1e6).toFixed(1)} MB`
    : null;

  return (
    <div className="relative w-full aspect-video bg-black rounded-lg overflow-hidden">
      <div ref={containerRef} style={{ width: "100%", height: "100%" }} />
      {progressLabel && (
        <div className="absolute inset-x-0 bottom-0 bg-black/70 px-4 py-2 text-center pointer-events-none">
          <p className="text-xs text-white/80">{progressLabel}</p>
          {progress && progress.phase === "rrd" && progress.total > 0 && (
            <div className="mt-1 h-1 bg-white/20 rounded-full overflow-hidden max-w-xs mx-auto">
              <div
                className="h-full bg-highlight rounded-full transition-all duration-200"
                style={{
                  width: `${Math.round((progress.loaded / progress.total) * 100)}%`,
                }}
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
