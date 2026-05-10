"use client";

import { useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

interface EpisodeNavProps {
  prevHref: string | null;
  prevLabel: string;
  nextHref: string | null;
  nextLabel: string;
}

export default function EpisodeNav({ prevHref, prevLabel, nextHref, nextLabel }: EpisodeNavProps) {
  const router = useRouter();

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      if (e.key === "ArrowLeft" && prevHref) {
        router.push(prevHref);
      } else if (e.key === "ArrowRight" && nextHref) {
        router.push(nextHref);
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [prevHref, nextHref, router]);

  return (
    <div className="flex items-center justify-between mb-6">
      {prevHref ? (
        <Link
          href={prevHref}
          className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-highlight transition-colors"
        >
          <span aria-hidden>&#8592;</span>
          <span>{prevLabel}</span>
        </Link>
      ) : (
        <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground opacity-40">
          <span aria-hidden>&#8592;</span>
          <span>Previous</span>
        </span>
      )}
      {nextHref ? (
        <Link
          href={nextHref}
          className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-highlight transition-colors"
        >
          <span>{nextLabel}</span>
          <span aria-hidden>&#8594;</span>
        </Link>
      ) : (
        <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground opacity-40">
          <span>Next</span>
          <span aria-hidden>&#8594;</span>
        </span>
      )}
    </div>
  );
}
