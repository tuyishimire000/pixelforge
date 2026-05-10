/**
 * Keyboard shortcut help overlay — toggled by pressing "?".
 */

import { useEffect, useState, useCallback } from "react";
import { X } from "lucide-react";

const SHORTCUTS = [
  { keys: ["1"], desc: "Dashboard" },
  { keys: ["2"], desc: "Tasks" },
  { keys: ["3"], desc: "Record" },
  { keys: ["4"], desc: "History" },
  { keys: ["5"], desc: "Settings" },
  { keys: ["Space"], desc: "Start / stop recording" },
  { keys: ["Esc"], desc: "Discard current recording" },
  { keys: ["Ctrl", "E"], desc: "Toggle teleoperation" },
  { keys: ["Ctrl", "M"], desc: "Toggle control mode (teleop/policy)" },
  { keys: ["F1"], desc: "Emergency stop" },
  { keys: ["?"], desc: "Toggle this help" },
];

export function ShortcutHelp() {
  const [open, setOpen] = useState(false);

  const handleKey = useCallback((e: KeyboardEvent) => {
    const target = e.target as HTMLElement;
    if (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable) return;
    if (e.key === "?" && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      setOpen((v) => !v);
    }
    if (e.key === "Escape" && open) {
      setOpen(false);
    }
  }, [open]);

  useEffect(() => {
    window.addEventListener("keydown", handleKey, true);
    return () => window.removeEventListener("keydown", handleKey, true);
  }, [handleKey]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 backdrop-blur-sm" onClick={() => setOpen(false)}>
      <div
        className="bg-card border border-border rounded-xl shadow-2xl p-6 max-w-md w-full mx-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-base font-semibold">Keyboard Shortcuts</h2>
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="text-muted-foreground hover:text-foreground transition-colors"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="space-y-2">
          {SHORTCUTS.map((s, i) => (
            <div key={i} className="flex items-center justify-between py-1">
              <span className="text-sm text-muted-foreground">{s.desc}</span>
              <div className="flex items-center gap-1">
                {s.keys.map((key) => (
                  <kbd
                    key={key}
                    className="inline-flex items-center justify-center min-w-[24px] h-6 px-1.5 rounded border border-border bg-muted text-xs font-mono"
                  >
                    {key}
                  </kbd>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
