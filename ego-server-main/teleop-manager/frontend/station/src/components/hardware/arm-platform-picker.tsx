/**
 * Searchable grouped dropdown for arm platform selection.
 * Extracted from hardware-setup.tsx.
 */

import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Search } from "lucide-react";

// ---------------------------------------------------------------------------
// Arm platforms grouped by tier (mirrors backend ARM_PLATFORM_INFO)
// ---------------------------------------------------------------------------

export const ARM_PLATFORMS: { tier: string; platforms: { value: string; label: string }[] }[] = [
  {
    tier: "Research",
    platforms: [
      { value: "yam", label: "YAM" },
      { value: "yam_pro", label: "YAM Pro" },
      { value: "piper", label: "PiPER" },
      { value: "arx_x5", label: "ARX-X5" },
      { value: "unitree_d1t", label: "Unitree D1-T" },
      { value: "viperx300s", label: "ViperX 300 S" },
      { value: "widowx250s", label: "WidowX 250 S" },
      { value: "xarm5", label: "xArm 5" },
      { value: "xarm6", label: "xArm 6" },
      { value: "xarm7", label: "xArm 7" },
    ],
  },
  {
    tier: "Industrial",
    platforms: [
      { value: "franka", label: "Franka Panda" },
      { value: "ur5e", label: "UR5e" },
      { value: "kinova_gen3", label: "Kinova Gen3" },
      { value: "kuka_iiwa", label: "KUKA LBR iiwa" },
    ],
  },
  {
    tier: "Hobby",
    platforms: [
      { value: "so100", label: "SO-100" },
      { value: "so101", label: "SO-101" },
      { value: "koch_v1_1", label: "Koch v1.1" },
      { value: "moss_v1", label: "Moss v1" },
    ],
  },
  {
    tier: "Other",
    platforms: [
      { value: "custom", label: "Custom" },
    ],
  },
];

/** Flat lookup: value -> label */
export const ARM_PLATFORM_LABEL: Record<string, string> = Object.fromEntries(
  ARM_PLATFORMS.flatMap((g) => g.platforms.map((p) => [p.value, p.label]))
);

export function ArmPlatformPicker({
  value,
  onChange,
}: {
  value: string | null;
  onChange: (platform: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Close on click outside
  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  // Focus input when opening
  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  const lowerQuery = query.toLowerCase();
  const filtered = ARM_PLATFORMS.map((group) => ({
    ...group,
    platforms: group.platforms.filter(
      (p) =>
        p.label.toLowerCase().includes(lowerQuery) ||
        p.value.toLowerCase().includes(lowerQuery) ||
        group.tier.toLowerCase().includes(lowerQuery)
    ),
  })).filter((g) => g.platforms.length > 0);

  const displayLabel = value ? (ARM_PLATFORM_LABEL[value] ?? value) : "Not set";

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => { setOpen(!open); setQuery(""); }}
        className="flex h-8 w-full items-center justify-between rounded-md border border-input bg-transparent px-3 text-[13px] transition-colors hover:bg-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className={value ? "" : "text-muted-foreground"}>{displayLabel}</span>
        <ChevronDown className="size-3.5 opacity-50" />
      </button>

      {open && (
        <div className="absolute z-50 mt-1 w-full rounded-md border bg-popover text-popover-foreground shadow-md">
          {/* Search input */}
          <div className="flex items-center gap-2 border-b px-2 py-1.5">
            <Search className="size-3.5 text-muted-foreground shrink-0" />
            <input
              ref={inputRef}
              type="text"
              placeholder="Search platforms..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="flex-1 bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
            />
          </div>

          {/* Scrollable options */}
          <div className="max-h-56 overflow-y-auto p-1">
            {/* "Not set" option */}
            {(!query || "not set".includes(lowerQuery)) && (
              <button
                type="button"
                onClick={() => { onChange(""); setOpen(false); }}
                className={`flex w-full items-center rounded-sm px-2 py-1.5 text-[13px] hover:bg-accent ${
                  !value ? "font-medium text-foreground" : "text-muted-foreground"
                }`}
              >
                Not set
              </button>
            )}

            {filtered.map((group) => (
              <div key={group.tier}>
                <div className="px-2 py-1 text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                  {group.tier}
                </div>
                {group.platforms.map((p) => (
                  <button
                    key={p.value}
                    type="button"
                    onClick={() => { onChange(p.value); setOpen(false); }}
                    className={`flex w-full items-center rounded-sm px-2 py-1.5 text-[13px] hover:bg-accent ${
                      value === p.value ? "font-medium" : ""
                    }`}
                  >
                    {value === p.value && <Check className="size-3 mr-1.5 shrink-0" />}
                    {p.label}
                  </button>
                ))}
              </div>
            ))}

            {filtered.length === 0 && query && (
              <p className="px-2 py-3 text-center text-[12px] text-muted-foreground">
                No platforms match "{query}"
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
