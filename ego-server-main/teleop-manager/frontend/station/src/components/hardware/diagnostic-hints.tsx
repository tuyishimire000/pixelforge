/**
 * Error/warning hint list for CAN diagnostics.
 * Extracted from hardware-setup.tsx.
 */

import { AlertCircle } from "lucide-react";

export function DiagnosticHints({ hints }: { hints: string[] }) {
  if (hints.length === 0) return null;

  return (
    <div className="space-y-1.5">
      {hints.map((hint, i) => {
        const isError = hint.includes("No device") || hint.includes("bus error") || hint.includes("BUS-OFF");
        return (
          <div
            key={i}
            className={`flex items-start gap-1.5 rounded-lg border px-3 py-1.5 ${
              isError
                ? "border-destructive/30 bg-destructive/5"
                : "border-amber-500/30 bg-amber-500/5"
            }`}
          >
            <AlertCircle
              className={`size-3.5 shrink-0 mt-0.5 ${
                isError ? "text-destructive" : "text-amber-600"
              }`}
            />
            <span
              className={`text-[11px] ${
                isError ? "text-destructive" : "text-amber-700"
              }`}
            >
              {hint}
            </span>
          </div>
        );
      })}
    </div>
  );
}
