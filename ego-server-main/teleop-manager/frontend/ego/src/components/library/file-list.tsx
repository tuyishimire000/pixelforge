import { useMemo, useState, useCallback } from "react";
import { useRecorderStore } from "@/stores/recorder-store";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { cn } from "@/lib/utils";
import { Circle, AlertCircle, Play, FolderOpen, Trash2, CheckSquare, Square, XSquare } from "lucide-react";
import { commands } from "@/lib/tauri";
import type { ConversionStatus, EgorecListItem } from "@/lib/types";

function formatDuration(seconds: number): string {
  if (!isFinite(seconds) || seconds <= 0) return "0:00";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function StatusIcon({ status }: { status: ConversionStatus }) {
  switch (status) {
    case "streamable":
      return <Play className="size-3 text-success shrink-0" />;
    case "error":
      return <AlertCircle className="size-3 text-destructive shrink-0" />;
    default:
      return <Circle className="size-3 text-muted-foreground/40 shrink-0" />;
  }
}

/** Extract the display filename (last segment) from a possibly nested name. */
function displayName(name: string): string {
  const idx = name.lastIndexOf("/");
  return idx === -1 ? name : name.slice(idx + 1);
}

function Thumbnail({ file, port }: { file: EgorecListItem; port: number | null }) {
  if (!port || file.conversionStatus !== "streamable") {
    return (
      <div className="w-16 h-10 rounded bg-muted/50 flex items-center justify-center shrink-0">
        <Circle className="size-3 text-muted-foreground/30" />
      </div>
    );
  }

  const src = `http://localhost:${port}/stream/${encodeURIComponent(file.name)}`;

  return (
    <video
      src={src}
      preload="metadata"
      muted
      playsInline
      className="w-16 h-10 rounded bg-black object-cover shrink-0"
    />
  );
}

function FileItem({
  file,
  isSelected,
  isChecked,
  selectMode,
  status,
  port,
  onSelect,
  onDelete,
  onToggleCheck,
}: {
  file: EgorecListItem;
  isSelected: boolean;
  isChecked: boolean;
  selectMode: boolean;
  status: ConversionStatus;
  port: number | null;
  onSelect: () => void;
  onDelete: () => void;
  onToggleCheck: () => void;
}) {
  return (
    <div
      className={cn(
        "group flex items-start gap-2 px-2 py-1.5 rounded-lg transition-colors cursor-pointer",
        isSelected
          ? "bg-accent text-accent-foreground"
          : "hover:bg-hover text-foreground",
        isChecked && selectMode && "ring-1 ring-highlight/40 bg-highlight/5",
      )}
      onClick={selectMode ? onToggleCheck : onSelect}
    >
      {selectMode && (
        <button
          className="shrink-0 mt-0.5"
          onClick={(e) => { e.stopPropagation(); onToggleCheck(); }}
        >
          {isChecked ? (
            <CheckSquare className="size-4 text-highlight" />
          ) : (
            <Square className="size-4 text-muted-foreground" />
          )}
        </button>
      )}

      <Thumbnail file={file} port={port} />

      <div className="flex-1 min-w-0 flex flex-col gap-0.5">
        <div className="flex items-center gap-1.5 min-w-0">
          <StatusIcon status={status} />
          <span className="text-[11px] font-medium truncate flex-1">
            {displayName(file.name)}
          </span>
          {!selectMode && (
            <Button
              variant="ghost"
              size="icon"
              className="size-5 opacity-0 group-hover:opacity-100 shrink-0 text-muted-foreground hover:text-destructive"
              onClick={(e) => { e.stopPropagation(); onDelete(); }}
            >
              <Trash2 className="size-3" />
            </Button>
          )}
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          <Badge variant="inline">
            {formatDuration(file.durationS)}
          </Badge>
          <Badge variant="inline">
            {file.totalFrames}f
          </Badge>
          <Badge variant="inline">
            {formatSize(file.sizeBytes)}
          </Badge>
        </div>
      </div>
    </div>
  );
}

export function FileList() {
  const files = useRecorderStore((s) => s.files);
  const currentFile = useRecorderStore((s) => s.currentFile);
  const conversionStatus = useRecorderStore((s) => s.conversionStatus);
  const selectFile = useRecorderStore((s) => s.selectFile);
  const removeFile = useRecorderStore((s) => s.removeFile);
  const videoServerPort = useRecorderStore((s) => s.videoServerPort);

  const [deleting, setDeleting] = useState<string | null>(null);
  const [selectMode, setSelectMode] = useState(false);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [showBulkConfirm, setShowBulkConfirm] = useState(false);
  const [bulkDeleting, setBulkDeleting] = useState(false);

  const handleDelete = async (file: EgorecListItem) => {
    if (deleting) return;
    setDeleting(file.name);
    try {
      await commands.deleteLibraryFile(file.name);
      removeFile(file.name);
    } catch (err) {
      console.error("Failed to delete:", err);
    } finally {
      setDeleting(null);
    }
  };

  const toggleCheck = useCallback((name: string) => {
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(name)) {
        next.delete(name);
      } else {
        next.add(name);
      }
      return next;
    });
  }, []);

  const toggleSelectAll = useCallback(() => {
    if (checked.size === files.length) {
      setChecked(new Set());
    } else {
      setChecked(new Set(files.map((f) => f.name)));
    }
  }, [checked.size, files]);

  const exitSelectMode = useCallback(() => {
    setSelectMode(false);
    setChecked(new Set());
  }, []);

  const handleBulkDelete = useCallback(async () => {
    if (checked.size === 0) return;
    setBulkDeleting(true);
    try {
      const result = await commands.bulkDeleteFiles(Array.from(checked));
      // Remove deleted files from store
      for (const name of result.deleted) {
        removeFile(name);
      }
      if (result.failed.length > 0) {
        console.error("Some files failed to delete:", result.failed);
      }
      setChecked(new Set());
      setSelectMode(false);
    } catch (err) {
      console.error("Bulk delete failed:", err);
    } finally {
      setBulkDeleting(false);
      setShowBulkConfirm(false);
    }
  }, [checked, removeFile]);

  const checkedTotalSize = useMemo(() => {
    let total = 0;
    for (const f of files) {
      if (checked.has(f.name)) total += f.sizeBytes;
    }
    return total;
  }, [files, checked]);

  // Group files by dataset (subdirectory)
  const groups = useMemo(() => {
    const map = new Map<string, EgorecListItem[]>();
    for (const file of files) {
      const key = file.dataset ?? "";
      const arr = map.get(key) ?? [];
      arr.push(file);
      map.set(key, arr);
    }
    // Sort groups: root ("") first, then alphabetically
    return Array.from(map.entries()).sort((a, b) => {
      if (a[0] === "") return -1;
      if (b[0] === "") return 1;
      return a[0].localeCompare(b[0]);
    });
  }, [files]);

  const hasMultipleGroups = groups.length > 1 || (groups.length === 1 && groups[0]![0] !== "");

  return (
    <>
      <div className="flex flex-col h-full">
        {/* Select mode toolbar */}
        <div className="flex items-center gap-1 px-2 py-1 border-b border-border min-h-[32px]">
          {selectMode ? (
            <>
              <Button
                variant="ghost"
                size="sm"
                className="text-[10px] gap-1 h-6 px-1.5"
                onClick={toggleSelectAll}
              >
                {checked.size === files.length ? (
                  <XSquare className="size-3" />
                ) : (
                  <CheckSquare className="size-3" />
                )}
                {checked.size === files.length ? "None" : "All"}
              </Button>
              {checked.size > 0 && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-[10px] gap-1 h-6 px-1.5 text-destructive hover:text-destructive"
                  onClick={() => setShowBulkConfirm(true)}
                >
                  <Trash2 className="size-3" />
                  Delete {checked.size}
                </Button>
              )}
              <span className="text-[10px] text-muted-foreground ml-auto">
                {checked.size > 0 && formatSize(checkedTotalSize)}
              </span>
              <Button
                variant="ghost"
                size="sm"
                className="text-[10px] h-6 px-1.5"
                onClick={exitSelectMode}
              >
                Done
              </Button>
            </>
          ) : (
            <Button
              variant="ghost"
              size="sm"
              className="text-[10px] gap-1 h-6 px-1.5 ml-auto"
              onClick={() => setSelectMode(true)}
              disabled={files.length === 0}
            >
              <CheckSquare className="size-3" />
              Select
            </Button>
          )}
        </div>

        <ScrollArea className="flex-1">
          <div className="flex flex-col gap-0.5 p-1">
            {groups.map(([dataset, groupFiles]) => (
              <div key={dataset}>
                {/* Dataset header -- only show when files span multiple directories */}
                {hasMultipleGroups && (
                  <div className="flex items-center gap-1.5 px-3 py-1.5 mt-1 first:mt-0">
                    <FolderOpen className="size-3 text-muted-foreground shrink-0" />
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground truncate">
                      {dataset || "Root"}
                    </span>
                    <span className="text-[10px] text-muted-foreground/60 ml-auto tabular-nums">
                      {groupFiles.length}
                    </span>
                  </div>
                )}
                {groupFiles.map((file) => (
                  <FileItem
                    key={file.name}
                    file={file}
                    isSelected={file.name === currentFile}
                    isChecked={checked.has(file.name)}
                    selectMode={selectMode}
                    status={conversionStatus[file.name] ?? file.conversionStatus}
                    port={videoServerPort}
                    onSelect={() => selectFile(file.name)}
                    onDelete={() => handleDelete(file)}
                    onToggleCheck={() => toggleCheck(file.name)}
                  />
                ))}
              </div>
            ))}
          </div>
        </ScrollArea>
      </div>

      <ConfirmDialog
        open={showBulkConfirm}
        title={`Delete ${checked.size} file${checked.size !== 1 ? "s" : ""}?`}
        description={`This will permanently delete ${formatSize(checkedTotalSize)} of recordings from disk. This cannot be undone.`}
        confirmLabel={`Delete ${checked.size} file${checked.size !== 1 ? "s" : ""}`}
        destructive
        loading={bulkDeleting}
        onConfirm={handleBulkDelete}
        onCancel={() => setShowBulkConfirm(false)}
      />
    </>
  );
}
