import { buildCatalog, paginate } from "@/lib/catalog";
import SegmentTable from "@/components/SegmentTable";
import Pagination from "@/components/Pagination";
import Link from "next/link";
import { cookies } from "next/headers";

export const dynamic = "force-dynamic";

interface TaskPageProps {
  params: Promise<{ task: string }>;
  searchParams: Promise<{ page?: string }>;
}

export default async function TaskPage({ params, searchParams }: TaskPageProps) {
  const { task } = await params;
  const { page: pageParam } = await searchParams;
  const decoded = decodeURIComponent(task);
  const requestedPage = parseInt(pageParam ?? "1", 10) || 1;

  let catalog;
  try {
    const cookieStore = await cookies();
    const token = cookieStore.get("access_token")?.value ?? "";
    catalog = await buildCatalog(token);
  } catch {
    catalog = { tasks: [], categories: [] };
  }

  // Find subcategory across all categories
  let allSegments: typeof catalog.tasks[0]["segments"] = [];
  let subcategoryName = decoded;
  for (const cat of catalog.categories) {
    const sub = cat.subcategories.find((s) => s.subcategory === decoded);
    if (sub) {
      allSegments = sub.segments;
      subcategoryName = sub.subcategory;
      break;
    }
  }

  // Fallback: try matching by old task/directory name
  if (allSegments.length === 0) {
    const taskGroup = catalog.tasks.find((t) => t.task === decoded);
    if (taskGroup) {
      allSegments = taskGroup.segments;
      subcategoryName = taskGroup.segments[0]?.subcategory ?? decoded;
    }
  }

  if (allSegments.length === 0) {
    return (
      <div className="p-6 md:p-8">
        <h1 className="font-serif text-2xl text-foreground mb-2">
          Not found
        </h1>
        <p className="text-sm text-muted-foreground mb-6">
          No segments found for &ldquo;{decoded}&rdquo;.
        </p>
        <Link
          href="/ego"
          className="text-sm text-highlight hover:underline"
        >
          &larr; Back to catalog
        </Link>
      </div>
    );
  }

  const { items: segments, page, totalPages, total } = paginate(allSegments, requestedPage);

  return (
    <div className="p-6 md:p-8">
      <nav className="flex items-center gap-1.5 text-sm text-muted-foreground mb-4 min-w-0">
        <Link href="/ego" className="text-highlight hover:underline shrink-0">
          Home
        </Link>
        <span className="text-muted-foreground/50 shrink-0">/</span>
        <span className="text-foreground truncate min-w-0">{subcategoryName}</span>
      </nav>

      <h1 className="font-serif text-2xl text-foreground mb-1">
        {subcategoryName}
      </h1>
      <p className="text-sm text-muted-foreground mb-6">
        {total} segment{total !== 1 ? "s" : ""}
      </p>

      <SegmentTable segments={segments} task={task} basePath="/ego" />
      <Pagination currentPage={page} totalPages={totalPages} basePath={`/ego/${task}`} />
    </div>
  );
}
