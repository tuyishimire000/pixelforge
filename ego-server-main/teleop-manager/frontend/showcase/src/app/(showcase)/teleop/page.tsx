import { fetchTeleopCatalog } from "@/lib/api";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { jwtVerify } from "jose";
import Link from "next/link";
import { ClickableRow } from "@/components/ClickableRow";
import DownloadPanel from "@/components/DownloadPanel";

export const dynamic = "force-dynamic";

function formatDuration(sec: number): string {
  if (sec <= 0) return "---";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function formatBytes(bytes: number | null): string {
  if (!bytes || bytes <= 0) return "---";
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${(bytes / 1e3).toFixed(0)} KB`;
}

export default async function TeleopCatalogPage() {
  const cookieStore = await cookies();
  const token = cookieStore.get("access_token")?.value;

  if (!token) redirect("/login");

  let customer: string = "Customer";
  try {
    const secret = new TextEncoder().encode(process.env.JWT_SECRET);
    const { payload } = await jwtVerify(token, secret);
    customer = (payload.name as string) ?? (payload.customer as string) ?? "Customer";
  } catch {
    redirect("/login");
  }

  let catalog;
  try {
    catalog = await fetchTeleopCatalog(token);
  } catch {
    catalog = { datasets: [], total: 0 };
  }

  const totalEpisodes = catalog.datasets.reduce((n, d) => n + d.total_episodes, 0);
  const totalDuration = catalog.datasets.reduce((n, d) => n + d.total_duration_secs, 0);

  return (
    <div className="p-6 md:p-8">
      <p className="text-sm text-muted-foreground mb-6">
        Welcome, {customer}
      </p>

      <h1 className="font-serif text-2xl text-foreground mb-1">
        Teleop Datasets
      </h1>
      <p className="text-sm text-muted-foreground mb-8">
        {catalog.datasets.length === 0
          ? "No teleop datasets available."
          : `${catalog.datasets.length} dataset${catalog.datasets.length !== 1 ? "s" : ""} \u2014 ${totalEpisodes} episodes \u2014 ${formatDuration(totalDuration)} total`}
      </p>

      <DownloadPanel mode="teleop" exampleTask={catalog.datasets[0]?.task_name} />

      {catalog.datasets.length === 0 ? (
        <div className="bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-8 text-center text-muted-foreground text-sm">
          No teleop data available yet.
        </div>
      ) : (
        <div className="bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl overflow-hidden">
          <table className="w-full border-collapse">
            <thead>
              <tr className="border-b border-separator">
                <th className="px-5 py-2.5 text-left text-xs text-muted-foreground uppercase tracking-wider font-medium">
                  Task Name
                </th>
                <th className="px-5 py-2.5 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
                  Episodes
                </th>
                <th className="hidden md:table-cell px-5 py-2.5 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
                  Frames
                </th>
                <th className="hidden md:table-cell px-5 py-2.5 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
                  Duration
                </th>
                <th className="hidden md:table-cell px-5 py-2.5 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
                  Size
                </th>
              </tr>
            </thead>
            <tbody>
              {catalog.datasets.map((ds) => (
                <ClickableRow key={ds.id} href={`/teleop/${ds.id}`}>
                  <td className="px-5 py-3 text-sm text-foreground">
                    {ds.task_name}
                  </td>
                  <td className="px-5 py-3 text-sm text-muted-foreground text-right tabular-nums">
                    {ds.total_episodes}
                  </td>
                  <td className="hidden md:table-cell px-5 py-3 text-sm text-muted-foreground text-right tabular-nums">
                    {ds.total_frames.toLocaleString()}
                  </td>
                  <td className="hidden md:table-cell px-5 py-3 text-sm text-muted-foreground text-right tabular-nums">
                    {formatDuration(ds.total_duration_secs)}
                  </td>
                  <td className="hidden md:table-cell px-5 py-3 text-sm text-muted-foreground text-right tabular-nums">
                    {formatBytes(ds.total_bytes)}
                  </td>
                </ClickableRow>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
