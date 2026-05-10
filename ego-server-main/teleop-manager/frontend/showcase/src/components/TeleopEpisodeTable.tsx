"use client";

import { useRouter } from "next/navigation";
import type { TeleopEpisode } from "@/types/teleop";
import ThumbnailCell from "@/components/ThumbnailCell";

interface TeleopEpisodeTableProps {
  episodes: TeleopEpisode[];
  datasetId: string;
}

function formatDuration(sec: number): string {
  if (sec <= 0) return "---";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

export default function TeleopEpisodeTable({ episodes, datasetId }: TeleopEpisodeTableProps) {
  const router = useRouter();

  return (
    <table className="w-full border-collapse">
      <thead>
        <tr className="border-b border-separator">
          <th className="px-4 py-3 text-left text-xs text-muted-foreground uppercase tracking-wider font-medium w-24">
            {/* Thumbnail column — no heading text */}
          </th>
          <th className="px-4 py-3 text-left text-xs text-muted-foreground uppercase tracking-wider font-medium">
            Episode
          </th>
          <th className="hidden md:table-cell px-4 py-3 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
            Frames
          </th>
          <th className="hidden md:table-cell px-4 py-3 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
            Duration
          </th>
          <th className="hidden md:table-cell px-4 py-3 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
            Cameras
          </th>
        </tr>
      </thead>
      <tbody>
        {episodes.map((ep) => {
          const camCount = ep.video_paths ? Object.keys(ep.video_paths).length : 0;
          return (
            <tr
              key={ep.id}
              className="border-b border-separator hover:bg-hover transition-colors cursor-pointer"
              onClick={() => router.push(`/teleop/${datasetId}/${ep.id}`)}
            >
              <td className="px-4 py-3">
                <ThumbnailCell thumbnailUrl={ep.thumbnail_url} />
              </td>
              <td className="px-4 py-3 text-sm text-foreground font-mono">
                Episode {ep.episode_index}
              </td>
              <td className="hidden md:table-cell px-4 py-3 text-sm text-muted-foreground text-right tabular-nums">
                {ep.frame_count}
              </td>
              <td className="hidden md:table-cell px-4 py-3 text-sm text-muted-foreground text-right tabular-nums">
                {formatDuration(ep.duration_secs)}
              </td>
              <td className="hidden md:table-cell px-4 py-3 text-sm text-muted-foreground text-right tabular-nums">
                {camCount}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
