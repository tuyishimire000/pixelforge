import Link from "next/link";

interface PaginationProps {
  currentPage: number;
  totalPages: number;
  basePath: string;
}

export default function Pagination({ currentPage, totalPages, basePath }: PaginationProps) {
  if (totalPages <= 1) return null;

  const prevHref = currentPage > 1 ? `${basePath}?page=${currentPage - 1}` : null;
  const nextHref = currentPage < totalPages ? `${basePath}?page=${currentPage + 1}` : null;

  return (
    <div className="flex items-center justify-between mt-6">
      {prevHref ? (
        <Link
          href={prevHref}
          className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-highlight transition-colors"
        >
          <span aria-hidden>&#8592;</span>
          <span>Previous</span>
        </Link>
      ) : (
        <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground opacity-40 pointer-events-none select-none">
          <span aria-hidden>&#8592;</span>
          <span>Previous</span>
        </span>
      )}

      <span className="text-sm text-muted-foreground">
        Page {currentPage} of {totalPages}
      </span>

      {nextHref ? (
        <Link
          href={nextHref}
          className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-highlight transition-colors"
        >
          <span>Next</span>
          <span aria-hidden>&#8594;</span>
        </Link>
      ) : (
        <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground opacity-40 pointer-events-none select-none">
          <span>Next</span>
          <span aria-hidden>&#8594;</span>
        </span>
      )}
    </div>
  );
}
