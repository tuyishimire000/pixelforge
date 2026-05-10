import { buildCatalog } from "@/lib/catalog";
import { jwtVerify } from "jose";

export const dynamic = "force-dynamic";
import Link from "next/link";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { ClickableRow } from "@/components/ClickableRow";
import DownloadPanel from "@/components/DownloadPanel";

function formatDuration(sec: number): string {
  if (sec <= 0) return "---";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

export default async function EgoShowcasePage() {
  const cookieStore = await cookies();
  const token = cookieStore.get("access_token")?.value;

  if (!token) {
    redirect("/login");
  }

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
    catalog = await buildCatalog(token);
  } catch {
    catalog = { tasks: [], categories: [] };
  }

  const totalSegments = catalog.categories.reduce(
    (n, c) => n + c.segmentCount,
    0
  );
  const totalDuration = catalog.categories.reduce(
    (n, c) => n + c.totalDurationSec,
    0
  );
  const totalSubcategories = catalog.categories.reduce(
    (n, c) => n + c.subcategories.length,
    0
  );

  return (
    <div className="p-6 md:p-8">
      {/* Customer greeting */}
      <p className="text-sm text-muted-foreground mb-6">
        Welcome, {customer}
      </p>

      <h1 className="font-serif text-2xl text-foreground mb-1">
        Ego Data Catalog
      </h1>
      <p className="text-sm text-muted-foreground mb-8">
        {catalog.categories.length === 0
          ? "No processed segments found."
          : `${totalSegments} segments across ${totalSubcategories} subcategor${totalSubcategories !== 1 ? "ies" : "y"} \u2014 ${formatDuration(totalDuration)} total`}
      </p>

      <DownloadPanel mode="ego" exampleTask={catalog.categories[0]?.category} />

      {catalog.categories.length === 0 ? (
        <div className="bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-8 text-center text-muted-foreground text-sm">
          No data available yet.
        </div>
      ) : (
        <div className="flex flex-col gap-6">
          {catalog.categories.map((cat) => (
            <div
              key={cat.category}
              className="bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl overflow-hidden"
            >
              {/* Category header */}
              <div className="px-5 py-3 border-b border-separator flex items-center justify-between">
                <h2 className="text-sm font-semibold text-foreground">
                  {cat.category}
                </h2>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {cat.segmentCount} segment{cat.segmentCount !== 1 ? "s" : ""}{" "}
                  &middot; {formatDuration(cat.totalDurationSec)}
                </span>
              </div>

              {/* Subcategory rows */}
              <table className="w-full border-collapse">
                <thead>
                  <tr className="border-b border-separator">
                    <th className="px-5 py-2.5 text-left text-xs text-muted-foreground uppercase tracking-wider font-medium">
                      Subcategory
                    </th>
                    <th className="px-5 py-2.5 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
                      Segments
                    </th>
                    <th className="hidden md:table-cell px-5 py-2.5 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
                      Total Duration
                    </th>
                    <th className="hidden md:table-cell px-5 py-2.5 text-right text-xs text-muted-foreground uppercase tracking-wider font-medium">
                      Avg Duration
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {cat.subcategories.map((sub) => {
                    const avg =
                      sub.segmentCount > 0
                        ? sub.totalDurationSec / sub.segmentCount
                        : 0;
                    const href = `/ego/${encodeURIComponent(sub.subcategory)}`;
                    return (
                      <ClickableRow
                        key={sub.subcategory}
                        href={href}
                      >
                        <td className="px-5 py-3 text-sm text-foreground">
                          {sub.subcategory}
                        </td>
                        <td className="px-5 py-3 text-sm text-muted-foreground text-right tabular-nums">
                          {sub.segmentCount}
                        </td>
                        <td className="hidden md:table-cell px-5 py-3 text-sm text-muted-foreground text-right tabular-nums">
                          {formatDuration(sub.totalDurationSec)}
                        </td>
                        <td className="hidden md:table-cell px-5 py-3 text-sm text-muted-foreground text-right tabular-nums">
                          {formatDuration(avg)}
                        </td>
                      </ClickableRow>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
