import { Badge } from "@/components/ui/badge";
import {
  MODEL_TEMPLATE_INFO,
  MODEL_TEMPLATE_DEFS,
  ROBOT_TYPE_LABELS,
  type ModelTemplate,
} from "@/lib/robot-config";
import { cn } from "@/lib/utils";

interface ModelTemplateCardProps {
  template: ModelTemplate;
  selected: boolean;
  onClick: () => void;
  compact?: boolean;
}

export function ModelTemplateCard({
  template,
  selected,
  onClick,
  compact,
}: ModelTemplateCardProps) {
  const info = MODEL_TEMPLATE_INFO[template];
  const def = MODEL_TEMPLATE_DEFS[template];
  const cameraCount = def.camera_preset.includes("4cam")
    ? 4
    : def.camera_preset.includes("3cam")
      ? 3
      : def.camera_preset.includes("wrist_top")
        ? 2
        : 1;

  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "rounded-lg border text-left transition-colors hover:bg-muted/50",
        compact ? "px-2.5 py-1.5" : "p-3",
        selected
          ? "border-highlight bg-highlight/5 ring-1 ring-highlight"
          : "border-border",
      )}
    >
      <div className={cn("flex items-center gap-2", compact ? "justify-between" : "")}>
        <p className={cn("font-medium", compact ? "text-xs" : "text-sm")}>
          {info.label}
        </p>
        {compact && (
          <span className="text-[10px] text-muted-foreground shrink-0">
            {cameraCount} cam
          </span>
        )}
      </div>
      {!compact && (
        <>
          <p className="text-xs text-muted-foreground mt-0.5">
            {info.description}
          </p>
          <div className="flex flex-wrap gap-1.5 mt-2">
            <Badge variant="inline">
              {ROBOT_TYPE_LABELS[def.robot_type]}
            </Badge>
            <Badge variant="inline">{cameraCount} cam</Badge>
          </div>
        </>
      )}
    </button>
  );
}
