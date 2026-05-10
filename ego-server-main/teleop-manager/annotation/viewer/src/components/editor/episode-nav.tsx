import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { ChevronLeft, ChevronRight, FileCheck, FileText } from "lucide-react";
import type { EpisodeListItem } from "@/lib/types";
import { useTimelineStore } from "@/stores/timeline-store";

export interface EpisodeNavProps {
  episodes: EpisodeListItem[];
  currentId: string | null;
  onSelect: (id: string) => void;
}

export function EpisodeNav({ episodes, currentId, onSelect }: EpisodeNavProps) {
  const isDirty = useTimelineStore((s) => s.isDirty);
  const [datasetFilter, setDatasetFilter] = useState("all");

  const datasets = useMemo(() => {
    const names = new Set<string>();
    for (const ep of episodes) {
      if (ep.datasetName) names.add(ep.datasetName);
    }
    return Array.from(names).sort();
  }, [episodes]);

  const filteredEpisodes = useMemo(
    () =>
      datasetFilter === "all"
        ? episodes
        : episodes.filter((ep) => ep.datasetName === datasetFilter),
    [episodes, datasetFilter],
  );

  const currentIndex = filteredEpisodes.findIndex((e) => e.id === currentId);

  const canPrev = currentIndex > 0;
  const canNext = currentIndex >= 0 && currentIndex < filteredEpisodes.length - 1;

  const guardedSelect = useCallback(
    (id: string) => {
      if (isDirty) {
        const ok = window.confirm(
          "You have unsaved changes. Switch episode anyway?",
        );
        if (!ok) return;
      }
      onSelect(id);
    },
    [isDirty, onSelect],
  );

  const goPrev = useCallback(() => {
    if (canPrev) guardedSelect(filteredEpisodes[currentIndex - 1]!.id);
  }, [canPrev, currentIndex, filteredEpisodes, guardedSelect]);

  const goNext = useCallback(() => {
    if (canNext) guardedSelect(filteredEpisodes[currentIndex + 1]!.id);
  }, [canNext, currentIndex, filteredEpisodes, guardedSelect]);

  // Keyboard shortcuts: [ / ] for prev/next
  useEffect(() => {
    function handler(e: KeyboardEvent) {
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement ||
        (e.target instanceof HTMLElement && e.target.isContentEditable)
      )
        return;

      if (e.code === "BracketLeft" && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
        e.preventDefault();
        goPrev();
      }
      if (e.code === "BracketRight" && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
        e.preventDefault();
        goNext();
      }
    }
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [goPrev, goNext]);

  const showDatasetFilter = datasets.length > 1;
  const showDatasetLabel = datasets.length > 1;

  return (
    <div className="flex flex-col gap-2">
      {/* Dataset filter */}
      {showDatasetFilter && (
        <Select value={datasetFilter} onValueChange={setDatasetFilter}>
          <SelectTrigger className="h-7 text-[12px]">
            <SelectValue placeholder="All datasets" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All datasets ({episodes.length})</SelectItem>
            {datasets.map((ds) => {
              const count = episodes.filter((ep) => ep.datasetName === ds).length;
              return (
                <SelectItem key={ds} value={ds}>
                  {ds} ({count})
                </SelectItem>
              );
            })}
          </SelectContent>
        </Select>
      )}

      {/* Prev / position / Next */}
      <div className="flex items-center gap-2">
        <Button
          variant="outline"
          size="xs"
          onClick={goPrev}
          disabled={!canPrev}
          aria-label="Previous episode"
        >
          <ChevronLeft className="size-3.5" />
        </Button>
        <span className="text-[12px] text-muted-foreground tabular-nums flex-1 text-center">
          {currentIndex >= 0
            ? `${currentIndex + 1} / ${filteredEpisodes.length}`
            : `${filteredEpisodes.length} episodes`}
        </span>
        <Button
          variant="outline"
          size="xs"
          onClick={goNext}
          disabled={!canNext}
          aria-label="Next episode"
        >
          <ChevronRight className="size-3.5" />
        </Button>
      </div>

      {/* Episode list */}
      <ScrollArea className="max-h-[300px]">
        <div className="flex flex-col gap-0.5">
          {filteredEpisodes.map((ep) => (
            <button
              key={ep.id}
              onClick={() => guardedSelect(ep.id)}
              className={cn(
                "flex items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] transition-colors hover:bg-muted/50",
                ep.id === currentId && "bg-muted text-foreground",
              )}
            >
              {ep.hasEdits ? (
                <FileCheck className="size-3.5 text-success shrink-0" />
              ) : (
                <FileText className="size-3.5 text-muted-foreground shrink-0" />
              )}
              <div className="truncate flex-1 flex flex-col gap-0">
                <span className="truncate">
                  Ep {String(ep.episodeIndex).padStart(3, "0")}
                </span>
                {showDatasetLabel && (
                  <span className="text-[10px] text-muted-foreground truncate">
                    {ep.datasetName}
                  </span>
                )}
              </div>
              <span className="text-[10px] text-muted-foreground tabular-nums shrink-0">
                {ep.segmentCount} seg
              </span>
            </button>
          ))}
        </div>
      </ScrollArea>
    </div>
  );
}
