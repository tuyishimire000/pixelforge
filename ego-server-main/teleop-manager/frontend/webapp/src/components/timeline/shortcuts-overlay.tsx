// Keyboard shortcuts reference panel for the timeline editor.
// Renders as an absolutely positioned overlay below the "?" button.
// Closes on click outside or pressing Escape.

import { useEffect, useRef } from "react";

// ---- Shortcut definitions ----

const PLAYBACK_SHORTCUTS = [
  { keys: "Space", action: "Play / Pause" },
  { keys: "\u2190 / \u2192", action: "Frame step" },
  { keys: "Shift + \u2190 / \u2192", action: "1s jump" },
  { keys: "[ / ]", action: "Speed down / up" },
];

const EDITING_SHORTCUTS = [
  { keys: "S", action: "Split at playhead" },
  { keys: "M", action: "Merge with next" },
  { keys: "Delete", action: "Delete segment" },
  { keys: "Ctrl+Z", action: "Undo" },
  { keys: "Ctrl+Shift+Z", action: "Redo" },
];

// ---- Component ----

export interface ShortcutsOverlayProps {
  onClose: () => void;
}

export function ShortcutsOverlay({ onClose }: ShortcutsOverlayProps) {
  const panelRef = useRef<HTMLDivElement>(null);

  // Close on click outside
  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        onClose();
      }
    }
    // Delay attaching to avoid capturing the same click that opened the panel
    const timer = setTimeout(() => {
      document.addEventListener("mousedown", handleClickOutside);
    }, 0);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, [onClose]);

  // Close on Escape
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  return (
    <div
      ref={panelRef}
      className="absolute right-0 top-8 z-50 w-[360px] bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12)] p-4"
    >
      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground mb-3">
        Keyboard Shortcuts
      </p>

      <div className="grid grid-cols-2 gap-x-6 gap-y-0">
        {/* Playback column */}
        <div className="flex flex-col gap-1.5">
          <p className="text-[10px] font-medium text-muted-foreground/70 mb-0.5">
            Playback
          </p>
          {PLAYBACK_SHORTCUTS.map((s) => (
            <ShortcutRow key={s.keys} keys={s.keys} action={s.action} />
          ))}
        </div>

        {/* Editing column */}
        <div className="flex flex-col gap-1.5">
          <p className="text-[10px] font-medium text-muted-foreground/70 mb-0.5">
            Editing
          </p>
          {EDITING_SHORTCUTS.map((s) => (
            <ShortcutRow key={s.keys} keys={s.keys} action={s.action} />
          ))}
        </div>
      </div>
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
