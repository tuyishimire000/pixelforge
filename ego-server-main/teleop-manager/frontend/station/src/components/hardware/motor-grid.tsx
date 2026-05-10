/**
 * 6-dot motor status indicator.
 * Extracted from hardware-setup.tsx.
 */

import type { CanDiagnostics } from "@/lib/tauri";

export function MotorGrid({ diagnostics }: { diagnostics: CanDiagnostics | null }) {
  if (!diagnostics) return null;

  return (
    <div className="flex items-center gap-1" title="Motors 1-6">
      {diagnostics.motors.map((m) => (
        <div
          key={m.motor_id}
          className={`w-2 h-2 rounded-full ${
            m.responded ? "bg-green-500" : "bg-gray-400"
          }`}
          title={`Motor ${m.motor_id} (${m.motor_type}): ${m.responded ? "OK" : "No response"}`}
        />
      ))}
    </div>
  );
}
