"use client";

import { useEffect, useState, useCallback } from "react";
import SyncVideoPlayer, { type VideoSource } from "@/components/SyncVideoPlayer";
import ParquetViewer from "@/components/ParquetViewer";
import { cn } from "@/lib/utils";
import type { RobotConfig } from "@/types/teleop";

// ─── Types ───────────────────────────────────────────────────────────────────

export type { RobotConfig };

export interface EpisodeMeta {
  index: number;
  frames: number;
  duration: number;
  cameras: string[];
}

interface TeleopEpisodeViewerProps {
  datasetId: string;
  episodeId: string;
  videoPaths: Record<string, string> | null;
  episodeMeta?: EpisodeMeta;
  robotConfig?: RobotConfig | null;
  cameraConfig?: Array<Record<string, unknown>> | null;
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

const ROBOT_TYPE_LABELS: Record<string, string> = {
  single_arm: "Single Arm",
  bimanual: "Bimanual",
};

const ARM_PLATFORM_LABELS: Record<string, string> = {
  so100: "SO-100", so101: "SO-101", koch_v1_1: "Koch v1.1",
  moss_v1: "Moss v1", yam: "YAM", yam_pro: "YAM Pro",
  piper: "PiPER", arx_x5: "ARX-X5", unitree_d1t: "Unitree D1-T",
  viperx300s: "ViperX 300 S", widowx250s: "WidowX 250 S",
  xarm5: "xArm 5", xarm6: "xArm 6", xarm7: "xArm 7",
  franka: "Franka Panda", ur5e: "UR5e", kinova_gen3: "Kinova Gen3",
  kuka_iiwa: "KUKA LBR iiwa", custom: "Custom",
};

// ─── Info panel ──────────────────────────────────────────────────────────────

function InfoPanel({ meta, robotConfig, cameraConfig }: { meta?: EpisodeMeta; robotConfig?: RobotConfig | null; cameraConfig?: Array<Record<string, unknown>> | null }) {
  if (!meta && !robotConfig) {
    return <p className="text-sm text-muted-foreground py-6 text-center">No metadata available.</p>;
  }

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      {meta && (
        <div className="bg-card/50 backdrop-blur rounded-xl border border-border p-5 space-y-4">
          <p className="text-xs text-muted-foreground uppercase tracking-wider font-medium">Episode</p>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <p className="text-xs text-muted-foreground mb-0.5">Index</p>
              <p className="text-sm text-foreground">{meta.index}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground mb-0.5">Frames</p>
              <p className="text-sm text-foreground">{meta.frames}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground mb-0.5">Duration</p>
              <p className="text-sm text-foreground">
                {meta.duration > 0
                  ? `${Math.floor(meta.duration / 60)}m ${Math.floor(meta.duration % 60)}s`
                  : "---"}
              </p>
            </div>
            <div className="col-span-2">
              <p className="text-xs text-muted-foreground mb-0.5">Cameras</p>
              <div className="flex flex-col gap-1">
                {cameraConfig && cameraConfig.length > 0
                  ? cameraConfig.map((cam, i) => (
                      <div key={i} className="text-xs">
                        <span className="font-mono text-foreground">{cam.role as string}</span>
                        <span className="text-muted-foreground ml-1.5">
                          {cam.name as string ?? cam.type as string ?? "unknown"}
                          {cam.width && cam.height ? ` · ${cam.width}×${cam.height}` : ""}
                          {cam.fps ? ` @ ${cam.fps}fps` : ""}
                        </span>
                      </div>
                    ))
                  : meta.cameras.length > 0
                    ? meta.cameras.map((name) => (
                        <p key={name} className="text-sm text-foreground font-mono text-xs">{name}</p>
                      ))
                    : <p className="text-sm text-muted-foreground">---</p>}
              </div>
            </div>
          </div>
        </div>
      )}

      {robotConfig && (
        <div className="bg-card/50 backdrop-blur rounded-xl border border-border p-5 space-y-4">
          <p className="text-xs text-muted-foreground uppercase tracking-wider font-medium">Robot Config</p>
          <div className="grid grid-cols-2 gap-4">
            {robotConfig.robot_type && (
              <div>
                <p className="text-xs text-muted-foreground mb-0.5">Type</p>
                <p className="text-sm text-foreground">{ROBOT_TYPE_LABELS[robotConfig.robot_type] ?? robotConfig.robot_type}</p>
              </div>
            )}
            {(robotConfig.arm_platform || robotConfig.custom_arm_name) && (
              <div>
                <p className="text-xs text-muted-foreground mb-0.5">Arm</p>
                <p className="text-sm text-foreground">
                  {robotConfig.custom_arm_name || (robotConfig.arm_platform && ARM_PLATFORM_LABELS[robotConfig.arm_platform]) || robotConfig.arm_platform || "Unknown"}
                </p>
              </div>
            )}
          </div>
          {!cameraConfig && robotConfig.cameras && robotConfig.cameras.length > 0 && (
            <div>
              <p className="text-xs text-muted-foreground mb-0.5">Cameras</p>
              <div className="flex flex-col gap-0.5">
                {robotConfig.cameras.map((cam, i) => (
                  <p key={i} className="text-sm text-foreground font-mono text-xs">
                    {cam.name}{cam.resolution ? ` (${cam.resolution})` : ""}
                  </p>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ─── Main component ──────────────────────────────────────────────────────────

export default function TeleopEpisodeViewer({
  datasetId,
  episodeId,
  videoPaths,
  episodeMeta,
  robotConfig,
  cameraConfig,
}: TeleopEpisodeViewerProps) {
  const [videos, setVideos] = useState<VideoSource[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [videoTime, setVideoTime] = useState(0);
  const [seekTime, setSeekTime] = useState<number | undefined>(undefined);
  const [activeTab, setActiveTab] = useState<"data" | "info">("data");

  const handleTimeUpdate = useCallback((time: number) => {
    setVideoTime(time);
  }, []);

  const handleSeekToTime = useCallback((time: number) => {
    setSeekTime(time);
  }, []);

  useEffect(() => {
    if (!videoPaths || Object.keys(videoPaths).length === 0) {
      setLoading(false);
      return;
    }

    let cancelled = false;

    async function presignAll() {
      setLoading(true);
      setError(null);

      const entries = Object.entries(videoPaths!);
      const results: VideoSource[] = [];

      for (const [cameraName, videoKey] of entries) {
        try {
          const params = new URLSearchParams({
            dataset_id: datasetId,
            key: videoKey,
          });
          const res = await fetch(`/api/teleop/presign?${params}`);
          if (!res.ok) throw new Error(`Presign failed for ${cameraName}`);
          const data = await res.json();
          results.push({ name: cameraName, url: data.url });
        } catch (err) {
          console.error(`Failed to presign ${cameraName}:`, err);
        }
      }

      if (!cancelled) {
        if (results.length === 0) {
          setError("Failed to load videos");
        }
        setVideos(results);
        setLoading(false);
      }
    }

    presignAll();
    return () => { cancelled = true; };
  }, [datasetId, episodeId, videoPaths]);

  if (loading) {
    return (
      <div className="aspect-video bg-muted rounded-lg animate-pulse flex items-center justify-center">
        <span className="text-sm text-muted-foreground">Loading cameras...</span>
      </div>
    );
  }

  if (error || videos.length === 0) {
    return (
      <div className="space-y-4">
        <div className="aspect-video bg-card/50 border border-border rounded-lg flex items-center justify-center">
          <span className="text-sm text-muted-foreground">{error ?? "No videos available"}</span>
        </div>
        <ParquetViewer
          datasetId={datasetId}
          episodeId={episodeId}
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Video player — force single horizontal row */}
      <SyncVideoPlayer
        videos={videos}
        defaultSpeed={2}
        defaultGrid={videos.length > 1}
        gridCols={Math.min(videos.length, 4) as 1 | 2 | 3 | 4}
        showCameraFilter={videos.length > 1}
        onTimeUpdate={handleTimeUpdate}
        externalSeekTime={seekTime}
      />

      {/* Tab bar */}
      <div className="flex rounded-lg border border-border overflow-hidden w-fit">
        <button
          className={cn(
            "px-3 py-1.5 text-xs font-medium transition-colors",
            activeTab === "data"
              ? "bg-foreground text-background"
              : "text-muted-foreground hover:text-foreground",
          )}
          onClick={() => setActiveTab("data")}
        >
          Data
        </button>
        <button
          className={cn(
            "px-3 py-1.5 text-xs font-medium transition-colors border-l border-border",
            activeTab === "info"
              ? "bg-foreground text-background"
              : "text-muted-foreground hover:text-foreground",
          )}
          onClick={() => setActiveTab("info")}
        >
          Info
        </button>
      </div>

      {/* Tab content */}
      {activeTab === "data" && (
        <ParquetViewer
          datasetId={datasetId}
          episodeId={episodeId}
          currentVideoTime={videoTime}
          onSeekToTime={handleSeekToTime}
        />
      )}

      {activeTab === "info" && (
        <InfoPanel meta={episodeMeta} robotConfig={robotConfig} cameraConfig={cameraConfig} />
      )}
    </div>
  );
}
