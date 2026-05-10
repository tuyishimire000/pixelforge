"use client";

import { useRouter } from "next/navigation";
import type { Segment } from "@/types/catalog";
import ThumbnailCell from "@/components/ThumbnailCell";

interface SegmentTableProps {
  segments: Segment[];
  /** URL slug for the parent page (already encoded) */
  task: string;
  /** Base path prefix (e.g. "/ego") */
  basePath?: string;
}

function formatDuration(durationSec: number): string {
  if (durationSec === 0) return "---";
  const totalSeconds = Math.round(durationSec);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes === 0) return `${seconds}s`;
  return `${minutes}m ${seconds}s`;
}

export default function SegmentTable({ segments, task, basePath = "" }: SegmentTableProps) {
  const router = useRouter();

  return (
    <table className="w-full border-collapse">
      <thead>
        <tr className="border-b border-separator">
          <th className="px-4 py-3 text-left text-xs text-muted-foreground uppercase tracking-wider font-medium w-24">
            {/* Thumbnail column — no heading text */}
          </th>
          <th className="px-4 py-3 text-left text-xs text-muted-foreground uppercase tracking-wider font-medium">
            Segment
          </th>
          <th className="hidden md:table-cell px-4 py-3 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
            Duration
          </th>
        </tr>
      </thead>
      <tbody>
        {segments.map((segment) => (
          <tr
            key={segment.id}
            className="border-b border-separator hover:bg-hover transition-colors cursor-pointer"
            onClick={() => router.push(`${basePath}/${task}/${segment.id}`)}
          >
            <td className="px-4 py-3">
              <ThumbnailCell thumbnailUrl={segment.thumbnailUrl} />
            </td>
            <td className="px-4 py-3 text-sm text-foreground font-mono">
              {segment.id.slice(0, 8)}
            </td>
            <td className="hidden md:table-cell px-4 py-3 text-sm text-muted-foreground text-right tabular-nums">
              {formatDuration(segment.durationSec)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
