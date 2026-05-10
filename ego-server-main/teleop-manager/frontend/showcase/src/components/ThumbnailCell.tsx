"use client";

import { useEffect, useRef, useState } from "react";

interface ThumbnailCellProps {
  thumbnailUrl: string | null;
}

export default function ThumbnailCell({ thumbnailUrl }: ThumbnailCellProps) {
  const [visible, setVisible] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(false);
  const sentinelRef = useRef<HTMLDivElement>(null);

  // Defer mounting the <video> until the cell scrolls near the viewport
  useEffect(() => {
    const el = sentinelRef.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "200px" }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={sentinelRef} className="relative w-20 h-12">
      {(!loaded || error || !thumbnailUrl) && (
        <div className="absolute inset-0 bg-surface rounded animate-pulse" />
      )}
      {visible && thumbnailUrl && !error && (
        <video
          src={thumbnailUrl}
          muted
          preload="metadata"
          crossOrigin="anonymous"
          onLoadedData={() => setLoaded(true)}
          onError={() => setError(true)}
          className={`w-20 h-12 object-cover rounded transition-opacity duration-300 ${loaded ? "opacity-100" : "opacity-0"}`}
        />
      )}
    </div>
  );
}
