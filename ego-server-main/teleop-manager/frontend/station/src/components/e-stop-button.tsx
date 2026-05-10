/**
 * Always-visible emergency stop button.
 *
 * Fixed bottom-right, z-50, large red circle.
 * Calls commands.emergencyStop() directly for maximum reliability --
 * does NOT go through the Zustand store to avoid any intermediate failure.
 * Wraps in try/catch and NEVER shows an error to the user.
 *
 * Keyboard shortcut hint: F1
 */

import { commands } from "@/lib/tauri";

export function EStopButton() {
  const handleEmergencyStop = async () => {
    try {
      await commands.emergencyStop();
    } catch {
      // Intentionally swallowed -- e-stop must never show errors
    }
  };

  return (
    <button
      onClick={handleEmergencyStop}
      title="Emergency Stop (F1)"
      className="fixed bottom-6 right-6 z-50 flex h-16 w-16 items-center justify-center rounded-full bg-destructive text-white font-bold text-xs uppercase shadow-lg ring-4 ring-destructive/25 transition-transform active:scale-95 hover:bg-destructive/90 focus-visible:outline-none focus-visible:ring-ring focus-visible:ring-[3px]"
    >
      E-STOP
    </button>
  );
}
