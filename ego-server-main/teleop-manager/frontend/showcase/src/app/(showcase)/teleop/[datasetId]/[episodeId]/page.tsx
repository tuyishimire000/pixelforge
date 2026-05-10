import { fetchTeleopDataset } from "@/lib/api";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import Link from "next/link";
import TeleopEpisodeViewer from "@/components/TeleopEpisodeViewer";
import EpisodeNav from "@/components/EpisodeNav";

export const dynamic = "force-dynamic";

interface EpisodeViewerPageProps {
  params: Promise<{ datasetId: string; episodeId: string }>;
}

export default async function EpisodeViewerPage({ params }: EpisodeViewerPageProps) {
  const { datasetId, episodeId } = await params;

  const cookieStore = await cookies();
  const token = cookieStore.get("access_token")?.value;
  if (!token) redirect("/login");

  let detail;
  try {
    detail = await fetchTeleopDataset(token, datasetId);
  } catch {
    return (
      <div className="p-6 md:p-8">
        <p className="text-sm text-muted-foreground">
          Dataset not found.{" "}
          <Link href="/teleop" className="text-highlight hover:underline">
            Back to datasets
          </Link>
        </p>
      </div>
    );
  }

  const { dataset, episodes, robot_config } = detail;

  const episodeIndex = episodes.findIndex((ep) => ep.id === episodeId);
  const episode = episodes[episodeIndex];

  if (!episode) {
    return (
      <div className="p-6 md:p-8">
        <p className="text-sm text-muted-foreground">
          Episode not found.{" "}
          <Link href={`/teleop/${datasetId}`} className="text-highlight hover:underline">
            Back to {dataset.task_name}
          </Link>
        </p>
      </div>
    );
  }

  const prevEpisode = episodeIndex > 0 ? episodes[episodeIndex - 1] : null;
  const nextEpisode = episodeIndex < episodes.length - 1 ? episodes[episodeIndex + 1] : null;

  const cameraNames = episode.video_paths ? Object.keys(episode.video_paths) : [];

  return (
    <div className="p-4 md:p-6 lg:p-8 max-w-7xl mx-auto">
      {/* Breadcrumb */}
      <nav className="flex items-center gap-1.5 text-sm text-muted-foreground mb-4 min-w-0">
        <Link href="/teleop" className="text-highlight hover:underline shrink-0">
          Teleop
        </Link>
        <span className="text-muted-foreground/50 shrink-0">/</span>
        <Link href={`/teleop/${datasetId}`} className="text-highlight hover:underline truncate min-w-0">
          {dataset.task_name}
        </Link>
        <span className="text-muted-foreground/50 shrink-0">/</span>
        <span className="text-foreground shrink-0 whitespace-nowrap">Episode {episode.episode_index}</span>
      </nav>

      {/* Prev/Next navigation */}
      <EpisodeNav
        prevHref={prevEpisode ? `/teleop/${datasetId}/${prevEpisode.id}` : null}
        prevLabel={prevEpisode ? `Episode ${prevEpisode.episode_index}` : "Previous"}
        nextHref={nextEpisode ? `/teleop/${datasetId}/${nextEpisode.id}` : null}
        nextLabel={nextEpisode ? `Episode ${nextEpisode.episode_index}` : "Next"}
      />

      {/* Video player + tabbed data/info */}
      <div className="bg-card/50 backdrop-blur rounded-xl border border-border p-4">
        <TeleopEpisodeViewer
          datasetId={datasetId}
          episodeId={episodeId}
          videoPaths={episode.video_paths}
          episodeMeta={{
            index: episode.episode_index,
            frames: episode.frame_count,
            duration: episode.duration_secs,
            cameras: cameraNames,
          }}
          robotConfig={robot_config}
          cameraConfig={episode.camera_config}
        />
      </div>
    </div>
  );
}
