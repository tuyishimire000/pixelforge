// Selected segment narration display and editing panel.
//
// Shows narration text, AI/Edited distinction badges, label dropdown,
// confidence score, QC flags, and regenerate narration button.

import { useCallback } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { LabelDropdown } from "@/components/timeline/label-dropdown";
import { useTimelineStore } from "@/stores/timeline-store";
import type { VocabularyLabel } from "@/lib/types";

export interface NarrationPanelProps {
  labels: VocabularyLabel[];
  onRegenerate: (segmentId: string) => void;
  isRegenerating: boolean;
}

export function NarrationPanel({
  labels,
  onRegenerate,
  isRegenerating,
}: NarrationPanelProps) {
  const selectedSegmentId = useTimelineStore((s) => s.selectedSegmentId);
  const segments = useTimelineStore((s) => s.segments);
  const fps = useTimelineStore((s) => s.fps);

  const segment = selectedSegmentId
    ? segments.find((s) => s.id === selectedSegmentId)
    : null;

  const handleNarrationChange = useCallback(
    (e: React.ChangeEvent<HTMLTextAreaElement>) => {
      if (!selectedSegmentId) return;
      useTimelineStore.getState().updateNarration(selectedSegmentId, e.target.value);
    },
    [selectedSegmentId],
  );

  const handleLabelChange = useCallback(
    (labelId: string, labelText: string) => {
      if (!selectedSegmentId) return;
      useTimelineStore.getState().changeLabel(selectedSegmentId, labelId, labelText);
    },
    [selectedSegmentId],
  );

  const handleRegenerate = useCallback(() => {
    if (!selectedSegmentId) return;
    onRegenerate(selectedSegmentId);
  }, [selectedSegmentId, onRegenerate]);

  // ---- Empty state ----

  if (!segment) {
    return (
      <div className="flex-shrink-0 h-[200px] bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-4 flex items-center justify-center">
        <p className="text-muted-foreground text-[13px]">
          Select a segment on the timeline to view its narration
        </p>
      </div>
    );
  }

  // ---- Source distinction ----

  const isAiGenerated = segment.source === "ai_ensemble";
  const isAiRegenerated = segment.source === "ai_regenerated";
  const isManuallyEdited =
    segment.source === "manual" && segment.confidence !== null;
  const isManuallyCreated =
    segment.source === "manual" && segment.confidence === null;

  // Frame range display
  const startTime =
    fps > 0 ? (segment.start_frame / fps).toFixed(1) : segment.start_frame;
  const endTime =
    fps > 0 ? (segment.end_frame / fps).toFixed(1) : segment.end_frame;

  return (
    <div className="flex-shrink-0 bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-4 flex flex-col gap-3">
      {/* Header row: label dropdown, confidence, frame range, regenerate */}
      <div className="flex items-center gap-3 flex-wrap">
        <LabelDropdown
          labels={labels}
          value={segment.label}
          onChange={handleLabelChange}
        />

        {/* Source badge */}
        {isAiGenerated && (
          <Badge variant="inline" className="bg-info-soft text-info">
            AI
          </Badge>
        )}
        {isAiRegenerated && (
          <Badge variant="inline" className="bg-info-soft text-info">
            AI Regenerated
          </Badge>
        )}
        {isManuallyEdited && (
          <Badge variant="inline" className="bg-muted text-muted-foreground">
            Edited
          </Badge>
        )}

        {/* Confidence score */}
        {segment.confidence !== null && (
          <span className="font-mono text-[12px] text-muted-foreground">
            {(segment.confidence * 100).toFixed(0)}%
          </span>
        )}

        {/* Frame range */}
        <span className="text-[11px] text-muted-foreground ml-auto">
          {startTime}s &ndash; {endTime}s (frames {segment.start_frame}&ndash;
          {segment.end_frame})
        </span>

        {/* Regenerate button */}
        <Button
          variant="outline"
          size="sm"
          onClick={handleRegenerate}
          disabled={isManuallyCreated || isRegenerating}
          className="gap-1.5"
        >
          <RefreshCw
            className={`size-3.5 ${isRegenerating ? "animate-spin" : ""}`}
          />
          <span className="text-[12px]">Regenerate</span>
        </Button>
      </div>

      {/* QC flag warning */}
      {segment.needs_review && (
        <div className="flex items-center gap-2 bg-warning-soft rounded-lg px-3 py-2">
          <AlertTriangle className="size-4 text-warning shrink-0" />
          <span className="text-[12px] text-warning">
            Low consensus &mdash; VLMs disagreed on this segment
          </span>
        </div>
      )}

      {/* Narration textarea */}
      <Textarea
        value={segment.narration ?? ""}
        onChange={handleNarrationChange}
        placeholder="Add narration..."
        className={`text-[13px] leading-relaxed min-h-[80px] resize-none ${
          isAiGenerated || isAiRegenerated
            ? "italic text-muted-foreground"
            : ""
        }`}
      />
    </div>
  );
}
