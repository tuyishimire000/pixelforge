/**
 * Condition input components for eval trial scoring.
 *
 * Three types:
 * - BinaryConditionRow: Yes/No toggle buttons (large, chunky)
 * - CategoricalConditionRow: dropdown from predefined options
 * - NumericConditionRow: number input with optional min/max
 *
 * ConditionRow dispatches to the right component based on condition type.
 */

import { cn } from "@/lib/utils";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

// ---------------------------------------------------------------------------
// Types (matching EvalCondition from API schema)
// ---------------------------------------------------------------------------

export interface EvalCondition {
  id: string;
  label: string;
  type: "binary" | "categorical" | "numeric";
  required_for_success: boolean;
  order: number;
  description: string;
  options?: string[];
  min?: number;
  max?: number;
}

export type ConditionValue = boolean | string | number | null;

// ---------------------------------------------------------------------------
// Binary: Yes / No toggle
// ---------------------------------------------------------------------------

function BinaryConditionRow({
  condition,
  value,
  onChange,
  stageNumber,
}: {
  condition: EvalCondition;
  value: boolean | null;
  onChange: (v: boolean) => void;
  stageNumber?: number;
}) {
  return (
    <div>
      <div className="flex items-center gap-2">
        {stageNumber != null && (
          <span className="text-xs font-mono text-muted-foreground w-5 shrink-0">
            {stageNumber}.
          </span>
        )}
        <p className="text-sm font-medium flex-1">{condition.label}</p>
      </div>
      {condition.description && (
        <p className="text-xs text-muted-foreground mt-0.5 ml-7">{condition.description}</p>
      )}
      <div className="flex gap-2 mt-2 ml-7">
        <button
          type="button"
          onClick={() => onChange(true)}
          className={cn(
            "flex-1 h-11 rounded-md text-sm font-medium border-2 transition-colors",
            value === true
              ? "bg-emerald-500/15 text-emerald-600 border-emerald-500"
              : "bg-background border-input hover:bg-muted",
          )}
        >
          Yes
        </button>
        <button
          type="button"
          onClick={() => onChange(false)}
          className={cn(
            "flex-1 h-11 rounded-md text-sm font-medium border-2 transition-colors",
            value === false
              ? "bg-destructive/15 text-destructive border-destructive"
              : "bg-background border-input hover:bg-muted",
          )}
        >
          No
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Categorical: dropdown
// ---------------------------------------------------------------------------

function CategoricalConditionRow({
  condition,
  value,
  onChange,
}: {
  condition: EvalCondition;
  value: string | null;
  onChange: (v: string) => void;
}) {
  return (
    <div>
      <p className="text-sm font-medium">{condition.label}</p>
      {condition.description && (
        <p className="text-xs text-muted-foreground mt-0.5">{condition.description}</p>
      )}
      <Select value={value ?? ""} onValueChange={(v) => onChange(v)}>
        <SelectTrigger className="w-full mt-2">
          <SelectValue placeholder="Select…" />
        </SelectTrigger>
        <SelectContent>
          {condition.options?.map((opt) => (
            <SelectItem key={opt} value={opt}>
              {opt.replace(/_/g, " ")}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Numeric: number input
// ---------------------------------------------------------------------------

function NumericConditionRow({
  condition,
  value,
  onChange,
}: {
  condition: EvalCondition;
  value: number | null;
  onChange: (v: number) => void;
}) {
  return (
    <div>
      <p className="text-sm font-medium">{condition.label}</p>
      {condition.description && (
        <p className="text-xs text-muted-foreground mt-0.5">{condition.description}</p>
      )}
      <input
        type="number"
        className="w-full mt-2 h-10 rounded-md border border-input bg-background px-3 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-ring"
        value={value ?? ""}
        min={condition.min ?? undefined}
        max={condition.max ?? undefined}
        onChange={(e) => {
          const n = parseFloat(e.target.value);
          if (!isNaN(n)) onChange(n);
        }}
        placeholder={
          condition.min != null && condition.max != null
            ? `${condition.min}–${condition.max}`
            : undefined
        }
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Dispatcher
// ---------------------------------------------------------------------------

export function ConditionRow({
  condition,
  value,
  onChange,
  stageNumber,
}: {
  condition: EvalCondition;
  value: ConditionValue;
  onChange: (v: ConditionValue) => void;
  stageNumber?: number;
}) {
  switch (condition.type) {
    case "binary":
      return (
        <BinaryConditionRow
          condition={condition}
          value={value as boolean | null}
          onChange={onChange}
          stageNumber={stageNumber}
        />
      );
    case "categorical":
      return (
        <CategoricalConditionRow
          condition={condition}
          value={value as string | null}
          onChange={onChange}
        />
      );
    case "numeric":
      return (
        <NumericConditionRow
          condition={condition}
          value={value as number | null}
          onChange={onChange}
        />
      );
  }
}
