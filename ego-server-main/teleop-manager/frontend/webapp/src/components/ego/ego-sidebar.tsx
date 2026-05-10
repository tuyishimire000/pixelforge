// Ego sidebar: searchable dataset selector at top, episodes below.

import { useRef, useState } from "react";
import { useNavigate, useMatch, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import * as Popover from "@radix-ui/react-popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import {
  ChevronDown,
  FolderOpen,
  Film,
  Database,
  Search,
  X,
  List,
  ClipboardCheck,
  Loader2,
} from "lucide-react";
import {
  useEgoDatasets,
  useEgoEpisodes,
  useEgoEpisode,
  useEgoStats,
  egoKeys,
} from "@/lib/api/ego";
import { apiClient } from "@/lib/api-client";
import type { EgoDataset, EgoEpisode, PaginatedEgoEpisodes } from "@/lib/types";
import { useRole } from "@/hooks/use-role";
import { toast } from "sonner";

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function EpisodeItem({
  episode,
  isActive,
  onSelect,
}: {
  episode: EgoEpisode;
  isActive: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      onClick={onSelect}
      className={cn(
        "flex items-center gap-2 w-full px-3 py-1.5 rounded-md text-left transition-colors min-w-0",
        isActive
          ? "bg-accent text-accent-foreground"
          : "hover:bg-muted/50 text-foreground",
      )}
    >
      <Film className="size-3 shrink-0 text-muted-foreground" />
      <span className="text-[11px] truncate flex-1">
        {episode.session_name || episode.filename}
      </span>
      <span className="text-[10px] text-muted-foreground/60 tabular-nums shrink-0">
        {formatDuration(episode.duration_s)}
      </span>
    </button>
  );
}

function DatasetSelector({
  datasets,
  isLoading,
  selectedId,
  onSelect,
}: {
  datasets: EgoDataset[];
  isLoading: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const filtered =
    query.trim()
      ? datasets.filter((d) =>
          d.name.toLowerCase().includes(query.toLowerCase()),
        )
      : datasets;

  const selected = datasets.find((d) => d.id === selectedId);

  return (
    <Popover.Root open={open} onOpenChange={(o) => setOpen(o)}>
      <Popover.Trigger asChild>
        <button
          type="button"
          className={cn(
            "flex h-9 w-full items-center gap-2 rounded-md border border-input bg-transparent px-3 py-1.5 text-left text-[12px] transition-colors",
            "hover:bg-muted/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          <FolderOpen className="size-3.5 shrink-0 text-muted-foreground" />
          <span className="min-w-0 flex-1 truncate">
            {selected ? selected.name : "Select dataset…"}
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={4}
          className="z-50 w-[var(--radix-popover-trigger-width)] overflow-hidden bg-popover backdrop-blur-[var(--glass-blur)] border border-border rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12)] text-popover-foreground animate-in fade-in-0 zoom-in-95 outline-none"
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            setQuery("");
            inputRef.current?.focus();
          }}
        >
          <div className="flex items-center gap-2 px-2 py-2 border-b border-border">
            <Search className="size-3.5 shrink-0 text-muted-foreground" />
            <Input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search datasets…"
              className="h-8 flex-1 border-0 bg-transparent px-0 text-[12px] shadow-none focus-visible:ring-0"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="size-3" />
              </button>
            )}
          </div>
          <div className="max-h-[220px] overflow-y-auto p-1">
            {isLoading ? (
              <div className="space-y-1 py-2">
                {Array.from({ length: 5 }).map((_, i) => (
                  <Skeleton key={i} className="h-8 w-full" />
                ))}
              </div>
            ) : filtered.length === 0 ? (
              <p className="py-6 text-center text-[12px] text-muted-foreground">
                {query ? "No matching datasets" : "No datasets yet"}
              </p>
            ) : (
              filtered.map((ds) => (
                <button
                  key={ds.id}
                  type="button"
                  onClick={() => {
                    onSelect(ds.id);
                    setOpen(false);
                  }}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-[12px] transition-colors",
                    ds.id === selectedId
                      ? "bg-accent text-accent-foreground"
                      : "hover:bg-muted/50",
                  )}
                >
                  <FolderOpen className="size-3.5 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate">{ds.name}</span>
                  <span className="text-[10px] text-muted-foreground/60 tabular-nums">
                    {ds.episode_count}
                  </span>
                </button>
              ))
            )}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function EgoSidebar() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const { isManagerOrAdmin } = useRole();
  const { data: datasets = [], isLoading: datasetsLoading } = useEgoDatasets();
  const { data: stats } = useEgoStats();
  const [reviewLoading, setReviewLoading] = useState(false);

  const datasetMatch = useMatch("/ego/:datasetId");
  const episodeMatch = useMatch("/ego/episodes/:episodeId");

  const activeEpisodeId = episodeMatch?.params.episodeId ?? null;
  const rawDatasetId = datasetMatch?.params.datasetId;
  const activeDatasetId =
    rawDatasetId && rawDatasetId !== "episodes" ? rawDatasetId : null;

  const episodeQuery = useEgoEpisode(activeEpisodeId);
  const episodeDatasetId = episodeQuery.data?.dataset_id ?? null;
  const effectiveDatasetId = activeDatasetId ?? episodeDatasetId;

  const { data: episodes, isLoading: episodesLoading } = useEgoEpisodes(
    effectiveDatasetId,
  );

  const isInQueueMode = location.search.includes("queue=1");
  const isOnEpisodesTab = location.pathname === "/ego" && new URLSearchParams(location.search).get("tab") === "episodes";

  const handleSelectDataset = (id: string) => {
    navigate(`/ego/${id}`);
  };

  const handleStartReview = async () => {
    setReviewLoading(true);
    try {
      const data = await queryClient.fetchQuery({
        queryKey: egoKeys.reviewQueue(),
        queryFn: () => apiClient.get<PaginatedEgoEpisodes>("/api/v1/ego/review/queue"),
      });
      if (data.items.length > 0) {
        navigate(`/ego/episodes/${data.items[0]!.id}?queue=1`);
      } else {
        toast.info("No episodes need review right now");
      }
    } catch {
      toast.error("Failed to load review queue");
    } finally {
      setReviewLoading(false);
    }
  };

  return (
    <div className="w-72 shrink-0 flex flex-col border-r border-border h-full overflow-hidden">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-border px-4 py-3">
        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={() => navigate("/ego")}
            className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground hover:text-foreground transition-colors"
          >
            Datasets
          </button>
          {stats && (
            <span className="text-[10px] text-muted-foreground/60 tabular-nums">
              {stats.total_episodes} ep
            </span>
          )}
        </div>
        <DatasetSelector
          datasets={datasets}
          isLoading={datasetsLoading}
          selectedId={effectiveDatasetId}
          onSelect={handleSelectDataset}
        />
        <div className="flex flex-col gap-0.5">
          {isManagerOrAdmin && (
            <button
              type="button"
              onClick={() => navigate("/ego?tab=episodes")}
              className={cn(
                "flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-[11px] transition-colors",
                isOnEpisodesTab
                  ? "bg-accent text-accent-foreground"
                  : "hover:bg-muted/50 text-muted-foreground",
              )}
            >
              <List className="size-3" />
              All Episodes
            </button>
          )}
          {isManagerOrAdmin && (
            <button
              type="button"
              onClick={handleStartReview}
              disabled={reviewLoading}
              className={cn(
                "flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-[11px] transition-colors",
                isInQueueMode
                  ? "bg-accent text-accent-foreground"
                  : "hover:bg-muted/50 text-muted-foreground",
              )}
            >
              {reviewLoading ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <ClipboardCheck className="size-3" />
              )}
              Second Pass Review
            </button>
          )}
        </div>
      </div>

      {/* Episodes list */}
      <div className="flex flex-1 min-h-0 flex-col">
        <ScrollArea className="flex-1 overflow-hidden">
          <div className="flex flex-col gap-0.5 p-1.5">
            {!effectiveDatasetId ? (
              <div className="flex flex-col items-center justify-center py-12 text-muted-foreground gap-2">
                <Database className="size-8 opacity-40" />
                <span className="text-sm">Select a dataset</span>
              </div>
            ) : episodesLoading ? (
              <div className="space-y-1 py-1">
                {Array.from({ length: 5 }).map((_, i) => (
                  <Skeleton key={i} className="h-9 w-full" />
                ))}
              </div>
            ) : episodes && episodes.length > 0 ? (
              episodes.map((ep) => (
                <EpisodeItem
                  key={ep.id}
                  episode={ep}
                  isActive={ep.id === activeEpisodeId}
                  onSelect={() => navigate(`/ego/episodes/${ep.id}`)}
                />
              ))
            ) : (
              <p className="px-3 py-6 text-[12px] text-muted-foreground">
                No episodes in this dataset
              </p>
            )}
          </div>
        </ScrollArea>
      </div>
    </div>
  );
}
