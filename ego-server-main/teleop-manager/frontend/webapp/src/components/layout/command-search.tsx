import { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { Search } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import { useRole } from "@/hooks/use-role";
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from "@/components/ui/dialog";
import type { Task, Collection, Station, User } from "@/lib/types";
import * as VisuallyHidden from "@radix-ui/react-visually-hidden";

// ---------- Types ----------

interface SearchResult {
  id: string;
  type: "task" | "collection" | "station" | "user";
  label: string;
  sublabel: string;
  badge?: string;
  badgeClass?: string;
  href: string;
}

// ---------- Helpers ----------

function formatDate(iso: string) {
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

function timeAgo(iso: string | null) {
  if (!iso) return "never";
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

const STATUS_DOT: Record<string, string> = {
  active: "bg-green-500",
  idle: "bg-yellow-500",
  recording: "bg-blue-500",
  error: "bg-red-500",
  offline: "bg-muted-foreground/40",
};

const ROLE_BADGE: Record<string, string> = {
  admin: "bg-red-500/15 text-red-600 dark:text-red-400",
  manager: "bg-blue-500/15 text-blue-600 dark:text-blue-400",
  operator: "bg-muted text-muted-foreground",
};

const COLLECTION_STATUS_BADGE: Record<string, string> = {
  draft: "bg-muted text-muted-foreground",
  assigned: "bg-blue-500/15 text-blue-600 dark:text-blue-400",
  in_progress: "bg-green-500/15 text-green-600 dark:text-green-400",
  paused: "bg-yellow-500/15 text-yellow-600 dark:text-yellow-400",
  completed: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400",
  cancelled: "bg-red-500/15 text-red-600 dark:text-red-400",
};

// ---------- Component ----------

export function CommandSearch() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const { isOperator, isManagerOrAdmin } = useRole();

  // Global shortcut
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setOpen(true);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  // Reset on open
  useEffect(() => {
    if (open) {
      setQuery("");
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [open]);

  // Data queries — enabled only when open
  const { data: tasks } = useQuery<Task[]>({
    queryKey: ["tasks"],
    queryFn: () => apiClient.get<Task[]>("/api/v1/tasks"),
    enabled: open,
  });

  const { data: collections } = useQuery<Collection[]>({
    queryKey: ["collections"],
    queryFn: () => apiClient.get<Collection[]>("/api/v1/collections"),
    enabled: open && isManagerOrAdmin,
  });

  const { data: stations } = useQuery<Station[]>({
    queryKey: ["stations"],
    queryFn: () => apiClient.get<Station[]>("/api/v1/stations"),
    enabled: open && isManagerOrAdmin,
  });

  const { data: users } = useQuery<User[]>({
    queryKey: ["users"],
    queryFn: () => apiClient.get<User[]>("/api/v1/users"),
    enabled: open && isManagerOrAdmin,
  });

  // Build + filter results
  const results = useMemo(() => {
    const q = query.toLowerCase().trim();
    const out: SearchResult[] = [];

    // Tasks
    tasks
      ?.filter((t) => !t.is_archived && (!q || t.name.toLowerCase().includes(q)))
      .forEach((t) =>
        out.push({
          id: t.id,
          type: "task",
          label: t.name,
          sublabel: `${t.task_type.replace("_", " ")} · ${formatDate(t.created_at)}`,
          badge: t.task_type.replace("_", " "),
          badgeClass: "bg-muted text-muted-foreground",
          href: `/tasks/${t.id}`,
        })
      );

    if (isManagerOrAdmin) {
      // Collections
      collections
        ?.filter((c) => !q || (c.name ?? "").toLowerCase().includes(q))
        .forEach((c) => {
          const pct = c.target_episodes
            ? Math.round((c.completed_episodes / c.target_episodes) * 100)
            : 0;
          out.push({
            id: c.id,
            type: "collection",
            label: c.name ?? c.id.slice(0, 8),
            sublabel: `${c.completed_episodes}/${c.target_episodes} episodes (${pct}%)`,
            badge: c.status.replace("_", " "),
            badgeClass: COLLECTION_STATUS_BADGE[c.status] ?? "bg-muted text-muted-foreground",
            href: `/collections/${c.id}`,
          });
        });

      // Stations
      stations
        ?.filter((s) => !q || s.name.toLowerCase().includes(q))
        .forEach((s) =>
          out.push({
            id: s.id,
            type: "station",
            label: s.name,
            sublabel: `${s.status} · ${timeAgo(s.last_heartbeat)}`,
            badge: s.status,
            badgeClass: STATUS_DOT[s.status],
            href: `/stations/${s.id}`,
          })
        );

      // Users
      users
        ?.filter(
          (u) =>
            !q ||
            u.display_name.toLowerCase().includes(q) ||
            u.email.toLowerCase().includes(q)
        )
        .forEach((u) =>
          out.push({
            id: u.id,
            type: "user",
            label: u.display_name,
            sublabel: u.email,
            badge: u.role,
            badgeClass: ROLE_BADGE[u.role] ?? "bg-muted text-muted-foreground",
            href: "/users",
          })
        );
    }

    return out;
  }, [query, tasks, collections, stations, users, isManagerOrAdmin]);

  // Group for display
  const grouped = useMemo(() => {
    const groups: { type: string; label: string; items: SearchResult[] }[] = [];
    const types = [
      { type: "task", label: "Tasks" },
      { type: "collection", label: "Collections" },
      { type: "station", label: "Stations" },
      { type: "user", label: "Users" },
    ];
    for (const t of types) {
      const items = results.filter((r) => r.type === t.type);
      if (items.length) groups.push({ ...t, items });
    }
    return groups;
  }, [results]);

  // Clamp selected index
  useEffect(() => {
    setSelectedIndex(0);
  }, [query]);

  const select = useCallback(
    (result: SearchResult) => {
      setOpen(false);
      navigate(result.href);
    },
    [navigate]
  );

  // Keyboard navigation
  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIndex((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (results[selectedIndex]) select(results[selectedIndex]);
    }
  }

  // Scroll selected into view
  useEffect(() => {
    const el = listRef.current?.querySelector(`[data-index="${selectedIndex}"]`);
    el?.scrollIntoView({ block: "nearest" });
  }, [selectedIndex]);

  let flatIndex = -1;

  return (
    <>
      <button
        onClick={() => setOpen(true)}
        className="flex w-56 items-center gap-2 rounded-lg border border-border bg-muted/50 px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
      >
        <Search className="size-3.5" />
        <span className="hidden sm:inline">Search</span>
        <kbd className="pointer-events-none ml-auto hidden rounded border border-border bg-background px-1.5 py-0.5 text-[10px] font-medium sm:inline">
          ⌘K
        </kbd>
      </button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="p-0 gap-0 max-w-lg overflow-hidden">
          <VisuallyHidden.Root>
            <DialogTitle>Search</DialogTitle>
          </VisuallyHidden.Root>
          <div className="flex items-center gap-3 px-4 border-b border-border">
            <Search className="size-4 text-muted-foreground shrink-0" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Search tasks, collections, stations, users..."
              className="flex-1 bg-transparent py-3.5 text-lg outline-none placeholder:text-muted-foreground/60"
            />
          </div>

          <div ref={listRef} className="max-h-[360px] overflow-y-auto py-2">
            {results.length === 0 && query.trim() ? (
              <p className="px-4 py-8 text-center text-sm text-muted-foreground">
                No results for "{query}"
              </p>
            ) : results.length === 0 ? (
              <p className="px-4 py-8 text-center text-sm text-muted-foreground">
                Start typing to search…
              </p>
            ) : (
              grouped.map((group) => (
                <div key={group.type}>
                  <div className="px-4 py-1.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground/70">
                    {group.label}
                  </div>
                  {group.items.map((item) => {
                    flatIndex++;
                    const idx = flatIndex;
                    const isStation = item.type === "station";
                    return (
                      <button
                        key={item.id}
                        data-index={idx}
                        onClick={() => select(item)}
                        onMouseEnter={() => setSelectedIndex(idx)}
                        className={`flex w-full items-center gap-3 px-4 py-2 text-left text-sm transition-colors ${
                          idx === selectedIndex
                            ? "bg-muted"
                            : "hover:bg-muted/50"
                        }`}
                      >
                        {isStation ? (
                          <span
                            className={`size-2 shrink-0 rounded-full ${STATUS_DOT[item.badge ?? "offline"] ?? STATUS_DOT.offline}`}
                          />
                        ) : item.badge ? (
                          <span
                            className={`shrink-0 rounded-md px-1.5 py-0.5 text-[10px] font-medium capitalize ${item.badgeClass}`}
                          >
                            {item.badge}
                          </span>
                        ) : null}
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium">
                            {item.label}
                          </div>
                          <div className="truncate text-xs text-muted-foreground">
                            {item.sublabel}
                          </div>
                        </div>
                      </button>
                    );
                  })}
                </div>
              ))
            )}
          </div>

          <div className="flex items-center gap-3 border-t border-border px-4 py-2 text-[11px] text-muted-foreground">
            <span>
              <kbd className="rounded border border-border px-1 py-0.5 text-[10px]">↑↓</kbd> navigate
            </span>
            <span>
              <kbd className="rounded border border-border px-1 py-0.5 text-[10px]">↵</kbd> open
            </span>
            <span>
              <kbd className="rounded border border-border px-1 py-0.5 text-[10px]">esc</kbd> close
            </span>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
