import { buildCatalog } from "@/lib/catalog";
import SegmentViewer from "@/components/SegmentViewer";
import Link from "next/link";
import { cookies } from "next/headers";
import EpisodeNav from "@/components/EpisodeNav";

export const dynamic = "force-dynamic";

interface SegmentDetailPageProps {
  params: Promise<{ task: string; segmentId: string }>;
}

function formatSegmentLabel(segmentId: string): string {
  const parts = segmentId.split("__");
  return parts[parts.length - 1] ?? segmentId;
}

export default async function SegmentDetailPage({
  params,
}: SegmentDetailPageProps) {
  const { task, segmentId } = await params;

  const decodedTask = decodeURIComponent(task);
  const decodedSegmentId = decodeURIComponent(segmentId);

  let catalog;
  try {
    const cookieStore = await cookies();
    const token = cookieStore.get("access_token")?.value ?? "";
    catalog = await buildCatalog(token);
  } catch {
    catalog = { tasks: [], categories: [] };
  }

  // Find segments by subcategory name
  let segments: typeof catalog.tasks[0]["segments"] = [];
  for (const cat of catalog.categories) {
    const sub = cat.subcategories.find((s) => s.subcategory === decodedTask);
    if (sub) {
      segments = sub.segments;
      break;
    }
  }

  // Fallback: try matching by old task/directory name
  if (segments.length === 0) {
    const taskGroup = catalog.tasks.find((t) => t.task === decodedTask);
    if (taskGroup) {
      segments = taskGroup.segments;
    }
  }

  if (segments.length === 0) {
    return (
      <div className="p-4 md:p-6 lg:p-8 max-w-7xl mx-auto">
        <p className="text-sm text-muted-foreground">
          Segment not found.{" "}
          <Link href="/" className="text-highlight hover:underline">
            Back to catalog
          </Link>
        </p>
      </div>
    );
  }

  const segmentIndex = segments.findIndex(
    (s) => s.id === decodedSegmentId
  );
  const segment = segments[segmentIndex];

  if (!segment) {
    return (
      <div className="p-4 md:p-6 lg:p-8 max-w-7xl mx-auto">
        <p className="text-sm text-muted-foreground">
          Segment not found.{" "}
          <Link
            href={`/${task}`}
            className="text-highlight hover:underline"
          >
            Back to {decodedTask}
          </Link>
        </p>
      </div>
    );
  }

  const prevSegment =
    segmentIndex > 0 ? segments[segmentIndex - 1] : null;
  const nextSegment =
    segmentIndex < segments.length - 1
      ? segments[segmentIndex + 1]
      : null;

  const segmentLabel = formatSegmentLabel(decodedSegmentId);

  return (
    <div className="p-4 md:p-6 lg:p-8 max-w-7xl mx-auto">
      {/* Breadcrumb */}
      <nav className="flex items-center gap-1.5 text-sm text-muted-foreground mb-4 min-w-0">
        <Link href="/" className="text-highlight hover:underline shrink-0">
          Home
        </Link>
        <span className="text-muted-foreground/50 shrink-0">/</span>
        <Link
          href={`/${task}`}
          className="text-highlight hover:underline truncate min-w-0"
        >
          {segment.subcategory}
        </Link>
        <span className="text-muted-foreground/50 shrink-0">/</span>
        <span className="text-foreground truncate min-w-0">
          {segmentLabel}
        </span>
      </nav>

      {/* Prev/Next navigation */}
      <EpisodeNav
        prevHref={prevSegment ? `/${task}/${prevSegment.id}` : null}
        prevLabel={prevSegment ? formatSegmentLabel(prevSegment.id) : "Previous"}
        nextHref={nextSegment ? `/${task}/${nextSegment.id}` : null}
        nextLabel={nextSegment ? formatSegmentLabel(nextSegment.id) : "Next"}
      />

      {/* Side-by-side layout: video left, metadata right */}
      <div className="flex flex-col md:flex-row gap-6">
        {/* Left: video player */}
        <div className="md:flex-1 md:max-w-3xl">
          <SegmentViewer
            segmentId={segment.segmentId}
            hasOverlay={segment.hasOverlay}
            hasRrd={segment.hasRrd}
          />
        </div>

        {/* Right: metadata panel */}
        <aside className="md:w-72 flex-shrink-0">
          <div className="bg-card/50 backdrop-blur rounded-xl border border-border p-5 space-y-4">
            {/* Segment ID */}
            <div>
              <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                Segment
              </p>
              <p className="font-mono text-xs text-foreground break-all">
                {decodedSegmentId}
              </p>
            </div>

            {/* Category */}
            <div>
              <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                Category
              </p>
              <p className="text-sm text-foreground">{segment.category}</p>
            </div>

            {/* Subcategory */}
            <div>
              <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                Subcategory
              </p>
              <p className="text-sm text-foreground">{segment.subcategory}</p>
            </div>

            {/* Frame count */}
            <div>
              <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                Frames
              </p>
              <p className="text-sm text-foreground">
                {segment.frameCount > 0 ? segment.frameCount : "---"}
              </p>
            </div>

            {/* Duration */}
            <div>
              <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                Duration
              </p>
              <p className="text-sm text-foreground">
                {segment.durationSec > 0
                  ? `${Math.floor(segment.durationSec / 60)}m ${Math.floor(segment.durationSec % 60)}s`
                  : "---"}
              </p>
            </div>

            {/* Time range */}
            <div>
              <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                Time Range
              </p>
              <p className="text-sm text-foreground">
                {segment.startSec.toFixed(1)}s &ndash;{" "}
                {segment.endSec.toFixed(1)}s
              </p>
            </div>

            {/* Camera intrinsics */}
            {segment.cameraInfo && (
              <div>
                <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">
                  Camera Intrinsics
                </p>
                <div className="font-mono text-xs text-foreground space-y-0.5">
                  <p>fx: {segment.cameraInfo.fx.toFixed(1)}</p>
                  <p>fy: {segment.cameraInfo.fy.toFixed(1)}</p>
                  <p>ppx: {segment.cameraInfo.ppx.toFixed(1)}</p>
                  <p>ppy: {segment.cameraInfo.ppy.toFixed(1)}</p>
                </div>
              </div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
