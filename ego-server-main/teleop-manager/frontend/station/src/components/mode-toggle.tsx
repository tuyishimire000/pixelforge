import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "@/components/theme-provider";
import { cn } from "@/lib/utils";

const cycle = ["light", "dark", "system"] as const;

const icons = {
  light: Sun,
  dark: Moon,
  system: Monitor,
} as const;

export function ModeToggle() {
  const { theme, setTheme } = useTheme();
  const next = cycle[(cycle.indexOf(theme) + 1) % cycle.length];
  const Icon = icons[theme];

  return (
    <button
      onClick={() => setTheme(next)}
      className={cn(
        "inline-flex size-8 items-center justify-center rounded-md border border-border",
        "bg-muted text-muted-foreground transition-colors duration-200",
        "hover:bg-accent hover:text-foreground",
        "focus-visible:ring-highlight/25 focus-visible:ring-[3px] focus-visible:outline-none"
      )}
      title={`Theme: ${theme}`}
      aria-label={`Theme: ${theme}. Click for ${next}.`}
    >
      <Icon className="size-4" />
    </button>
  );
}
