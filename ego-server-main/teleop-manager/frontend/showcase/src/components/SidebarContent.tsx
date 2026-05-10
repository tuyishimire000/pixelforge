"use client";

import { useEffect, useState } from "react";
import type { CategoryGroup } from "@/types/catalog";
import Link from "next/link";
import { usePathname } from "next/navigation";

interface TeleopDatasetNav {
  id: string;
  task_name: string;
}

export type Mode = "ego" | "teleop";

interface SidebarContentProps {
  categories: CategoryGroup[];
  onNavigate?: () => void;
}

export function SidebarContent({ categories, onNavigate }: SidebarContentProps) {
  const pathname = usePathname();
  const mode: Mode = pathname.startsWith("/teleop") ? "teleop" : "ego";

  const [teleopDatasets, setTeleopDatasets] = useState<TeleopDatasetNav[]>([]);
  const [teleopLoaded, setTeleopLoaded] = useState(false);

  useEffect(() => {
    if (mode !== "teleop" || teleopLoaded) return;

    fetch("/api/teleop/catalog")
      .then((res) => (res.ok ? res.json() : { datasets: [] }))
      .then((data) => {
        setTeleopDatasets(
          (data.datasets ?? []).map((d: { id: string; task_name: string }) => ({
            id: d.id,
            task_name: d.task_name,
          })),
        );
        setTeleopLoaded(true);
      })
      .catch(() => setTeleopLoaded(true));
  }, [mode, teleopLoaded]);

  function isEgoActive(slug: string): boolean {
    const encoded = encodeURIComponent(slug);
    return pathname === `/ego/${encoded}` || pathname.startsWith(`/ego/${encoded}/`);
  }

  function isTeleopActive(id: string): boolean {
    return pathname === `/teleop/${id}` || pathname.startsWith(`/teleop/${id}/`);
  }

  return (
    <>
      {/* Mode toggle */}
      <div className="px-3 pt-3 pb-1">
        <div className="flex rounded-lg bg-black/20 p-0.5">
          <Link
            href="/ego"
            onClick={onNavigate}
            className={[
              "flex-1 text-center text-xs font-medium py-1.5 rounded-md transition-colors",
              mode === "ego"
                ? "bg-highlight/15 text-highlight"
                : "text-muted-foreground hover:text-foreground",
            ].join(" ")}
          >
            Ego
          </Link>
          <Link
            href="/teleop"
            onClick={onNavigate}
            className={[
              "flex-1 text-center text-xs font-medium py-1.5 rounded-md transition-colors",
              mode === "teleop"
                ? "bg-highlight/15 text-highlight"
                : "text-muted-foreground hover:text-foreground",
            ].join(" ")}
          >
            Teleop
          </Link>
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto py-2">
        {mode === "ego" ? (
          categories.length === 0 ? (
            <p className="px-4 py-3 text-xs text-muted-foreground">
              No tasks found
            </p>
          ) : (
            <div className="flex flex-col gap-3 px-2">
              {categories.map((cat) => (
                <div key={cat.category}>
                  <p className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">
                    {cat.category}
                  </p>
                  <ul className="flex flex-col gap-0.5">
                    {cat.subcategories.map((sub) => {
                      if (sub.segments.length === 0) return null;
                      const active = isEgoActive(sub.subcategory);
                      return (
                        <li key={sub.subcategory}>
                          <Link
                            href={`/ego/${encodeURIComponent(sub.subcategory)}`}
                            onClick={onNavigate}
                            className={[
                              "flex items-center justify-between px-2.5 py-1.5 rounded-lg text-sm transition-colors",
                              active
                                ? "bg-highlight-soft text-highlight font-medium"
                                : "text-foreground hover:bg-hover",
                            ].join(" ")}
                          >
                            <span className="truncate">{sub.subcategory}</span>
                            <span className="ml-2 text-xs text-muted-foreground tabular-nums flex-shrink-0">
                              {sub.segmentCount}
                            </span>
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))}
            </div>
          )
        ) : (
          !teleopLoaded ? (
            <div className="px-4 py-3 space-y-2 animate-pulse">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-6 bg-muted rounded" />
              ))}
            </div>
          ) : teleopDatasets.length === 0 ? (
            <p className="px-4 py-3 text-xs text-muted-foreground">
              No datasets found
            </p>
          ) : (
            <div className="flex flex-col gap-0.5 px-2">
              {teleopDatasets.map((ds) => {
                const active = isTeleopActive(ds.id);
                return (
                  <Link
                    key={ds.id}
                    href={`/teleop/${ds.id}`}
                    onClick={onNavigate}
                    className={[
                      "flex items-center px-2.5 py-1.5 rounded-lg text-sm transition-colors",
                      active
                        ? "bg-highlight-soft text-highlight font-medium"
                        : "text-foreground hover:bg-hover",
                    ].join(" ")}
                  >
                    <span className="truncate">{ds.task_name}</span>
                  </Link>
                );
              })}
            </div>
          )
        )}
      </nav>
    </>
  );
}
