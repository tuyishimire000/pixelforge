import { useEffect } from "react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { EditorPage } from "@/components/editor/editor-page";
import { useViewerStore } from "@/stores/viewer-store";
import { FolderOpen } from "lucide-react";

export function App() {
  const episodes = useViewerStore((s) => s.episodes);
  const outputDir = useViewerStore((s) => s.outputDir);
  const currentEpisodeId = useViewerStore((s) => s.currentEpisodeId);
  const setEpisodes = useViewerStore((s) => s.setEpisodes);
  const setOutputDir = useViewerStore((s) => s.setOutputDir);
  const selectEpisode = useViewerStore((s) => s.selectEpisode);

  // Fetch episode list on mount
  useEffect(() => {
    fetch("/api/episodes")
      .then((res) => {
        if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
        return res.json();
      })
      .then((data) => {
        setOutputDir(data.outputDir ?? "");
        setEpisodes(data.episodes ?? []);
        // Auto-select first episode
        if (data.episodes?.length > 0 && !currentEpisodeId) {
          selectEpisode(data.episodes[0].id);
        }
      })
      .catch((err) => {
        console.error("Failed to load episodes:", err);
      });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <TooltipProvider>
      <div className="h-screen flex flex-col bg-background text-foreground font-sans">
        {/* Header */}
        <header className="flex items-center gap-3 px-4 py-2 border-b border-border flex-shrink-0">
          <h1 className="font-serif text-[16px] font-bold">
            Annotation Viewer
          </h1>
          {outputDir && (
            <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground min-w-0">
              <FolderOpen className="size-3 shrink-0" />
              <span className="truncate">{outputDir}</span>
            </div>
          )}
          <span className="ml-auto text-[11px] text-muted-foreground tabular-nums">
            {episodes.length} episode{episodes.length !== 1 ? "s" : ""}
          </span>
        </header>

        {/* Main editor area */}
        <main className="flex-1 min-h-0 p-4">
          {episodes.length === 0 ? (
            <EmptyState />
          ) : (
            <EditorPage />
          )}
        </main>
      </div>
    </TooltipProvider>
  );
}

function EmptyState() {
  return (
    <div className="flex flex-col items-center justify-center h-full gap-4 text-muted-foreground">
      <FolderOpen className="size-12 opacity-40" />
      <div className="text-center space-y-2">
        <h2 className="font-serif text-[20px] text-foreground">
          No Episodes Found
        </h2>
        <p className="text-[13px] max-w-md">
          Start the viewer with a <code className="font-mono text-[12px] bg-muted px-1.5 py-0.5 rounded">--dir</code> argument
          pointing to your pipeline output directory.
        </p>
        <pre className="text-[11px] font-mono bg-muted/50 rounded-lg p-3 mt-3 text-left inline-block">
          bun run dev -- --dir /path/to/output
        </pre>
      </div>
    </div>
  );
}
