import { fetchTeleopDataset } from "@/lib/api";
import { paginate } from "@/lib/catalog";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import Link from "next/link";
import TeleopEpisodeTable from "@/components/TeleopEpisodeTable";
import Pagination from "@/components/Pagination";

export const dynamic = "force-dynamic";

function formatDuration(sec: number): string {
  if (sec <= 0) return "---";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

interface DatasetDetailPageProps {
  params: Promise<{ datasetId: string }>;
  searchParams: Promise<{ page?: string }>;
}

export default async function DatasetDetailPage({ params, searchParams }: DatasetDetailPageProps) {
  const { datasetId } = await params;
  const { page: pageParam } = await searchParams;
  const requestedPage = parseInt(pageParam ?? "1", 10) || 1;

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

  const { dataset, episodes: allEpisodes, camera_names } = detail;
  const { items: episodes, page, totalPages, total } = paginate(allEpisodes, requestedPage);

  return (
    <div className="p-6 md:p-8">
      {/* Breadcrumb */}
      <nav className="flex items-center gap-1.5 text-sm text-muted-foreground mb-4 min-w-0">
        <Link href="/teleop" className="text-highlight hover:underline shrink-0">
          Teleop
        </Link>
        <span className="text-muted-foreground/50 shrink-0">/</span>
        <span className="text-foreground truncate min-w-0">{dataset.task_name}</span>
      </nav>

      <h1 className="font-serif text-2xl text-foreground mb-1">
        {dataset.task_name}
      </h1>
      {dataset.task_description && (
        <p className="text-sm text-muted-foreground mb-2">
          {dataset.task_description}
        </p>
      )}
      <div className="flex items-center gap-4 text-sm text-muted-foreground mb-6 flex-wrap">
        <span>{dataset.total_episodes} episodes</span>
        <span>&middot;</span>
        <span>{formatDuration(dataset.total_duration_secs)}</span>
        <span className="hidden md:inline">&middot;</span>
        <span className="hidden md:inline">{dataset.total_frames.toLocaleString()} frames</span>
        {camera_names.length > 0 && (
          <>
            <span className="hidden md:inline">&middot;</span>
            <span className="hidden md:inline">{camera_names.length} camera{camera_names.length !== 1 ? "s" : ""}: {camera_names.join(", ")}</span>
          </>
        )}
      </div>

      {total === 0 ? (
        <div className="bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-8 text-center text-muted-foreground text-sm">
          No episodes found.
        </div>
      ) : (
        <TeleopEpisodeTable episodes={episodes} datasetId={datasetId} />
      )}
      <Pagination currentPage={page} totalPages={totalPages} basePath={`/teleop/${datasetId}`} />
    </div>
  );
}
