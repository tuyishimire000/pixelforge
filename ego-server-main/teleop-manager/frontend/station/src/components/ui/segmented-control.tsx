import * as React from "react";
import { cn } from "@/lib/utils";

interface SegmentedControlContext {
  value: string;
  onValueChange: (value: string) => void;
}

const Ctx = React.createContext<SegmentedControlContext | null>(null);

function SegmentedControl({
  value,
  onValueChange,
  className,
  children,
}: {
  value: string;
  onValueChange: (value: string) => void;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <Ctx.Provider value={{ value, onValueChange }}>
      <div
        data-slot="segmented-control"
        role="radiogroup"
        className={cn(
          "inline-flex h-10 items-center rounded-[10px] bg-muted p-[3px] text-muted-foreground",
          className,
        )}
      >
        {children}
      </div>
    </Ctx.Provider>
  );
}

function SegmentedControlItem({
  value,
  className,
  children,
}: {
  value: string;
  className?: string;
  children: React.ReactNode;
}) {
  const ctx = React.useContext(Ctx);
  if (!ctx) throw new Error("SegmentedControlItem must be used within SegmentedControl");
  const isActive = ctx.value === value;

  return (
    <button
      data-slot="segmented-control-item"
      type="button"
      role="radio"
      aria-checked={isActive}
      data-state={isActive ? "active" : "inactive"}
      className={cn(
        "inline-flex h-full items-center justify-center gap-1.5 whitespace-nowrap rounded-[7px] px-3 text-[12px] font-medium transition-all outline-none",
        "focus-visible:ring-highlight/25 focus-visible:ring-[3px]",
        isActive
          ? "bg-background text-foreground shadow-sm"
          : "hover:text-foreground/80",
        className,
      )}
      onClick={() => ctx.onValueChange(value)}
    >
      {children}
    </button>
  );
}

export { SegmentedControl, SegmentedControlItem };
