// Full-screen keyboard shortcut reference for the segment editor.
// Follows the style of src/components/timeline/shortcuts-overlay.tsx.

import { useEffect, useRef } from "react";

const PLAYBACK_SHORTCUTS = [
  { keys: "Space", action: "Play / Pause" },
  { keys: "J / K / L", action: "Shuttle: slow / stop / faster" },
  { keys: "\u2190 / \u2192", action: "Seek 5 seconds" },
  { keys: "Shift+\u2190 / \u2192", action: "Frame step" },
  { keys: ", / .", action: "Frame back / forward" },
  { keys: "Home / End", action: "Jump to start / end" },
];

const SEGMENT_SHORTCUTS = [
  { keys: "I", action: "Mark segment start" },
  { keys: "O", action: "Mark segment end" },
  { keys: "Shift+I", action: "Snap start to playhead" },
  { keys: "Shift+O", action: "Snap end to playhead" },
  { keys: "S", action: "Split at playhead" },
  { keys: "M", action: "Merge with next" },
  { keys: "X / Del", action: "Delete segment" },
  { keys: "< / >", action: "Nudge nearest boundary" },
];

const NAVIGATION_SHORTCUTS = [
  { keys: "Tab", action: "Next segment" },
  { keys: "Shift+Tab", action: "Previous segment" },
  { keys: "[ / ]", action: "Prev / next episode" },
  { keys: "Esc", action: "Deselect / cancel mark" },
];

const OTHER_SHORTCUTS = [
  { keys: "W", action: "Whole episode as one segment" },
  { keys: "Ctrl+Z", action: "Undo" },
  { keys: "Ctrl+Shift+Z", action: "Redo" },
  { keys: "Ctrl+X", action: "Clear all segments" },
  { keys: "?", action: "Toggle this panel" },
];

interface SegmentShortcutsOverlayProps {
  onClose: () => void;
}

export function SegmentShortcutsOverlay({
  onClose,
}: SegmentShortcutsOverlayProps) {
  const panelRef = useRef<HTMLDivElement>(null);

  // Close on click outside
  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        onClose();
      }
    }
    const timer = setTimeout(() => {
      document.addEventListener("mousedown", handleClick);
    }, 0);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("mousedown", handleClick);
    };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div
        ref={panelRef}
        className="w-[560px] max-w-[90vw] bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12)] p-5"
      >
        <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground mb-4">
          Keyboard Shortcuts
        </p>

        <div className="grid grid-cols-2 gap-x-8 gap-y-4">
          <ShortcutSection title="Playback" items={PLAYBACK_SHORTCUTS} />
          <ShortcutSection title="Segments" items={SEGMENT_SHORTCUTS} />
          <ShortcutSection title="Navigation" items={NAVIGATION_SHORTCUTS} />
          <ShortcutSection title="Other" items={OTHER_SHORTCUTS} />
        </div>
      </div>
    </div>
  );
}

function ShortcutSection({
  title,
  items,
}: {
  title: string;
  items: Array<{ keys: string; action: string }>;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-[10px] font-medium text-muted-foreground/70 mb-0.5">
        {title}
      </p>
      {items.map((s) => (
        <ShortcutRow key={s.keys} keys={s.keys} action={s.action} />
      ))}
    </div>
  );
}

function ShortcutRow({ keys, action }: { keys: string; action: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <kbd className="font-mono text-[10px] text-muted-foreground bg-muted/50 px-1.5 py-0.5 rounded shrink-0">
        {keys}
      </kbd>
      <span className="text-[11px] text-foreground text-right">{action}</span>
    </div>
  );
}
