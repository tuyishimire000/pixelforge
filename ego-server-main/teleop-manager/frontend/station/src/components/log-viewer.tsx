/**
 * Log viewer panel -- filterable, searchable, auto-scrolling log display.
 *
 * Shows Dora dataflow log entries with:
 *   - Node filter dropdown (all or specific node)
 *   - Severity filter buttons (all / stdout / stderr)
 *   - Free-text search across message content
 *   - Auto-scroll when user is at bottom, pauses when scrolled up
 *   - Stream start/stop toggle
 *   - Clear logs button
 *
 * Accessible only from the session home page (recording page stays focused).
 * Auto-starts log stream on mount when session is running, stops on unmount.
 */

import { useState, useRef, useEffect, useMemo, useCallback } from "react";
import { useSessionStore } from "@/stores/sessionStore";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Search, Trash2, Play, Pause } from "lucide-react";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";

// ---------------------------------------------------------------------------
// Node color assignment for visual differentiation
// ---------------------------------------------------------------------------

const NODE_COLORS = [
  "text-blue-400",
  "text-emerald-400",
  "text-purple-400",
  "text-amber-400",
  "text-cyan-400",
  "text-pink-400",
  "text-orange-400",
  "text-teal-400",
];

function nodeColorClass(node: string, nodeList: string[]): string {
  const idx = nodeList.indexOf(node);
  return NODE_COLORS[idx % NODE_COLORS.length] ?? NODE_COLORS[0];
}

// ---------------------------------------------------------------------------
// LogViewer
// ---------------------------------------------------------------------------

export function LogViewer() {
  const logEntries = useSessionStore((s) => s.logEntries);
  const logFilter = useSessionStore((s) => s.logFilter);
  const logStreamActive = useSessionStore((s) => s.logStreamActive);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const startLogStream = useSessionStore((s) => s.startLogStream);
  const stopLogStream = useSessionStore((s) => s.stopLogStream);
  const setLogFilter = useSessionStore((s) => s.setLogFilter);
  const clearLogs = useSessionStore((s) => s.clearLogs);

  const scrollRef = useRef<HTMLDivElement>(null);
  const isAtBottomRef = useRef(true);
  const searchTimerRef = useRef<ReturnType<typeof setTimeout>>(undefined);

  // Local search input state for responsive typing; debounce store updates
  const [searchInput, setSearchInput] = useState(logFilter.search);
  const handleSearchChange = useCallback(
    (value: string) => {
      setSearchInput(value);
      clearTimeout(searchTimerRef.current);
      searchTimerRef.current = setTimeout(() => {
        setLogFilter({ search: value });
      }, 300);
    },
    [setLogFilter],
  );
  // Clean up timer on unmount
  useEffect(() => () => clearTimeout(searchTimerRef.current), []);

  // Derive unique node names from log entries
  const nodeNames = useMemo(() => {
    const names = new Set<string>();
    for (const entry of logEntries) {
      if (entry.node) names.add(entry.node);
    }
    return Array.from(names).sort();
  }, [logEntries]);

  // Maximum entries to render in the DOM at once to prevent overload.
  // Older entries still exist in the store buffer for search/filter.
  const MAX_VISIBLE = 500;

  // Filtered entries (client-side on buffered entries)
  const filteredEntries = useMemo(() => {
    const filtered = logEntries.filter((entry) => {
      if (logFilter.node && entry.node !== logFilter.node) return false;
      if (logFilter.level && entry.stream !== logFilter.level) return false;
      if (
        logFilter.search &&
        !entry.message.toLowerCase().includes(logFilter.search.toLowerCase())
      )
        return false;
      return true;
    });
    // Only render the tail — keeps DOM size bounded
    if (filtered.length > MAX_VISIBLE) {
      return filtered.slice(filtered.length - MAX_VISIBLE);
    }
    return filtered;
  }, [logEntries, logFilter]);

  // Track scroll position to decide auto-scroll
  const handleScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    // "at bottom" if within 50px of the bottom
    isAtBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 50;
  }, []);

  // Auto-scroll when new entries arrive and user is at bottom
  useEffect(() => {
    if (isAtBottomRef.current && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [filteredEntries]);

  // Auto-start log stream on mount when session is running, stop on unmount
  useEffect(() => {
    if (sessionStatus === "running" && !logStreamActive) {
      startLogStream(logFilter.node ?? undefined);
    }
    return () => {
      stopLogStream();
    };
    // Only run on mount/unmount, not on every filter change
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // When node filter changes while stream is active: restart stream with new filter
  const handleNodeFilterChange = (node: string | null) => {
    setLogFilter({ node });
    if (logStreamActive) {
      stopLogStream().then(() => {
        clearLogs();
        startLogStream(node ?? undefined);
      });
    }
  };

  // Toggle stream
  const handleStreamToggle = () => {
    if (logStreamActive) {
      stopLogStream();
    } else {
      startLogStream(logFilter.node ?? undefined);
    }
  };

  return (
    <div className="flex flex-col h-full min-h-[200px]">
      {/* Toolbar */}
      <div className="flex items-center gap-2 px-3 py-2 border-b border-border flex-wrap">
        {/* Node filter */}
        <Select
          value={logFilter.node ?? "all"}
          onValueChange={(v) => handleNodeFilterChange(v === "all" ? null : v)}
        >
          <SelectTrigger size="sm" className="h-7 text-[11px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-[11px]">
              All Nodes
            </SelectItem>
            {nodeNames.map((name) => (
              <SelectItem key={name} value={name} className="text-[11px]">
                {name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        {/* Severity filter buttons */}
        <SegmentedControl
          value={logFilter.level ?? "all"}
          onValueChange={(v) => setLogFilter({ level: v === "all" ? null : v })}
          className="h-7"
        >
          <SegmentedControlItem value="all" className="px-2 text-[10px]">all</SegmentedControlItem>
          <SegmentedControlItem value="stdout" className="px-2 text-[10px]">stdout</SegmentedControlItem>
          <SegmentedControlItem value="stderr" className="px-2 text-[10px]">stderr</SegmentedControlItem>
        </SegmentedControl>

        {/* Search input */}
        <div className="relative flex-1 min-w-[120px]">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-3 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search logs..."
            value={searchInput}
            onChange={(e) => handleSearchChange(e.target.value)}
            className="w-full h-7 rounded-md border border-border bg-surface pl-7 pr-2 text-[11px] text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-highlight/25"
          />
        </div>

        {/* Clear logs */}
        <Button
          variant="ghost"
          size="icon"
          onClick={clearLogs}
          className="size-7"
          title="Clear logs"
        >
          <Trash2 className="size-3" />
        </Button>

        {/* Stream toggle */}
        <Button
          variant="ghost"
          size="icon"
          onClick={handleStreamToggle}
          className="size-7"
          title={logStreamActive ? "Pause log stream" : "Start log stream"}
        >
          {logStreamActive ? (
            <Pause className="size-3" />
          ) : (
            <Play className="size-3" />
          )}
        </Button>
      </div>

      {/* Log entries */}
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto overflow-x-hidden font-mono text-[11px] leading-[1.6] p-2 bg-surface/30"
      >
        {filteredEntries.length === 0 && (
          <div className="flex items-center justify-center h-full text-muted-foreground text-xs">
            {logEntries.length === 0
              ? "No log entries yet. Start a session to see logs."
              : "No entries match the current filters."}
          </div>
        )}

        {filteredEntries.map((entry, idx) => (
          <div
            key={`${entry.timestamp}-${idx}`}
            className="flex items-start gap-1.5 py-px hover:bg-surface/50 rounded-sm px-1"
          >
            {/* Timestamp */}
            <span className="text-muted-foreground shrink-0 select-all tabular-nums">
              {entry.timestamp}
            </span>

            {/* Stream indicator */}
            <span
              className={`shrink-0 ${
                entry.stream === "stderr"
                  ? "text-red-500"
                  : "text-muted-foreground"
              }`}
            >
              [{entry.stream}]
            </span>

            {/* Node name */}
            <span
              className={`shrink-0 ${nodeColorClass(entry.node, nodeNames)} rounded px-1 bg-surface/50`}
            >
              {entry.node}
            </span>

            {/* Message */}
            <span
              className={`break-all ${
                entry.stream === "stderr"
                  ? "text-red-400"
                  : "text-foreground"
              }`}
            >
              {entry.message}
            </span>
          </div>
        ))}
      </div>

      {/* Status bar */}
      <div className="flex items-center justify-between px-3 py-1 border-t border-border text-[10px] text-muted-foreground">
        <span>
          {filteredEntries.length === MAX_VISIBLE
            ? `${MAX_VISIBLE} shown / ${logEntries.length} total`
            : `${filteredEntries.length}${filteredEntries.length !== logEntries.length ? ` / ${logEntries.length}` : ""} entries`}
        </span>
        <span>
          {logStreamActive ? (
            <span className="flex items-center gap-1">
              <span className="relative flex size-1.5">
                <span className="absolute inline-flex size-full rounded-full opacity-75 animate-ping bg-emerald-500" />
                <span className="relative inline-flex size-1.5 rounded-full bg-emerald-500" />
              </span>
              Streaming
            </span>
          ) : (
            "Paused"
          )}
        </span>
      </div>
    </div>
  );
}
