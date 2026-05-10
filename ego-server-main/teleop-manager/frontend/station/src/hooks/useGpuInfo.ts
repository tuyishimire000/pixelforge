/**
 * Hook for polling GPU static info and live stats via Tauri commands.
 *
 * - On mount, calls `get_gpu_info` once for static GPU info (name, VRAM, CUDA).
 * - When `enabled` is true, polls `get_gpu_live_stats` every 2 seconds for
 *   real-time utilization, VRAM usage, and temperature.
 * - Cleans up interval on unmount or when disabled.
 */

import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { usePageVisible } from "@/hooks/usePageVisible";

// ---------------------------------------------------------------------------
// Types (mirror Rust GpuStaticInfo / GpuLiveStats from gpu_detect.rs)
// ---------------------------------------------------------------------------

export interface GpuStaticInfo {
  available: boolean;
  name: string;
  uuid: string;
  vram_total_mb: number;
  cuda_compute_major: number;
  cuda_compute_minor: number;
  driver_version: string;
  cuda_version: string;
}

export interface GpuLiveStats {
  vram_used_mb: number;
  vram_free_mb: number;
  utilization_gpu_pct: number;
  utilization_mem_pct: number;
  temperature_c: number;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

const POLL_INTERVAL_MS = 2_000;

export function useGpuInfo(enabled: boolean = true) {
  const [gpuInfo, setGpuInfo] = useState<GpuStaticInfo | null>(null);
  const [liveStats, setLiveStats] = useState<GpuLiveStats | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const mountedRef = useRef(true);
  const visible = usePageVisible();

  // Fetch static GPU info once on mount
  useEffect(() => {
    mountedRef.current = true;

    invoke<GpuStaticInfo>("get_gpu_info")
      .then((info) => {
        if (mountedRef.current) {
          setGpuInfo(info);
          setIsLoading(false);
        }
      })
      .catch((err) => {
        console.error("Failed to get GPU info:", err);
        if (mountedRef.current) {
          setIsLoading(false);
        }
      });

    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Poll live stats every 2 seconds when enabled, visible, and GPU is available
  useEffect(() => {
    if (!enabled || !gpuInfo?.available || !visible) return;

    let active = true;

    async function fetchLiveStats() {
      try {
        const stats = await invoke<GpuLiveStats | null>("get_gpu_live_stats");
        if (active) {
          setLiveStats(stats);
        }
      } catch (err) {
        console.error("Failed to get GPU live stats:", err);
      }
    }

    // Fetch immediately when becoming visible
    fetchLiveStats();
    const interval = setInterval(fetchLiveStats, POLL_INTERVAL_MS);

    return () => {
      active = false;
      clearInterval(interval);
    };
  }, [enabled, gpuInfo?.available, visible]);

  return { gpuInfo, liveStats, isLoading };
}
