// Right sidebar for the annotation viewer.
//
// Contains sections:
// 1. Episode Nav — prev/next + episode list
// 2. Segment Inspector — view/edit selected segment
// 3. Vocabulary Legend — color swatches + segment counts
// 4. Pipeline Summary — costs, agreement, adapter list
// 5. Episode Info — duration, frames, FPS

import { useCallback, useMemo } from "react";
import {
  AlertTriangle,
  Info,
  Palette,
  MousePointerClick,
  PanelRightClose,
  Download,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { ScrollArea } from "@/components/ui/scroll-area";
import { LabelDropdown } from "@/components/timeline/label-dropdown";
import { SaveIndicator } from "@/components/timeline/save-indicator";
import { EpisodeNav } from "./episode-nav";
import { SummaryPanel } from "./summary-panel";
import { useTimelineStore } from "@/stores/timeline-store";
import { hashColor } from "@/lib/color-utils";
import { deriveCanonicalLabelFromArmActions } from "@/lib/segment-label";
import type { SaveStatus, VocabularyLabel, EpisodeListItem, PipelineSummary } from "@/lib/types";

export interface EditorSidebarProps {
  labels: VocabularyLabel[];
  episodes: EpisodeListItem[];
  currentEpisodeId: string | null;
  onSelectEpisode: (id: string) => void;
  summary: PipelineSummary | null;
  saveStatus: SaveStatus;
  onToggleSidebar: () => void;
  onDownload: () => void;
}

export function EditorSidebar({
  labels,
  episodes,
  currentEpisodeId,
  onSelectEpisode,
  summary,
  saveStatus,
  onToggleSidebar,
  onDownload,
}: EditorSidebarProps) {
  return (
    <div className="w-[340px] min-w-0 min-h-0 flex-shrink-0 bg-card/50 backdrop-blur-[var(--glass-blur)] border border-border rounded-xl overflow-hidden flex flex-col">
      <div className="p-4 border-b border-border">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-serif text-[18px] font-bold truncate">
            Annotation Viewer
          </h3>
          <div className="flex items-center gap-1.5">
            <Button
              variant="ghost"
              size="xs"
              onClick={onDownload}
              className="h-6 px-1.5"
              aria-label="Download edited JSON"
              title="Download edited JSON"
            >
              <Download className="size-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="xs"
              onClick={onToggleSidebar}
              className="h-6 px-1.5"
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
            >
              <PanelRightClose className="size-3.5" />
            </Button>
          </div>
        </div>
        <div className="mt-2">
          <SaveIndicator status={saveStatus} />
        </div>
      </div>
      <ScrollArea className="min-h-0 flex-1">
        <div className="min-w-0 p-4 flex flex-col gap-4">
          <EpisodeNav
            episodes={episodes}
            currentId={currentEpisodeId}
            onSelect={onSelectEpisode}
          />

          <hr className="border-border" />

          <SegmentInspector labels={labels} />

          <hr className="border-border" />

          <VocabularyLegend labels={labels} />

          <hr className="border-border" />

          <SummaryPanel summary={summary} />

          <hr className="border-border" />

          <EpisodeInfoSection />
        </div>
      </ScrollArea>
    </div>
  );
}

// ─── Segment Inspector ──────────────────────────────────────────────────────

function SegmentInspector({ labels }: { labels: VocabularyLabel[] }) {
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

  const armEntries = useMemo(
    () =>
      segment?.arm_actions
        ? Object.entries(segment.arm_actions).sort(([a], [b]) => {
            const order = ["left", "right", "single"];
            const ai = order.indexOf(a);
            const bi = order.indexOf(b);
            if (ai === -1 && bi === -1) return a.localeCompare(b);
            if (ai === -1) return 1;
            if (bi === -1) return -1;
            return ai - bi;
          })
        : [],
    [segment],
  );
  const isBimanual = armEntries.length >= 2;

  const handleArmLabelChange = useCallback(
    (arm: string, _labelId: string, labelText: string) => {
      if (!selectedSegmentId || !segment) return;

      const nextArmActions = {
        ...(segment.arm_actions ?? {}),
        [arm]: { label: labelText },
      };

      const canonicalText = deriveCanonicalLabelFromArmActions(nextArmActions);
      const canonicalLabel =
        labels.find((l) => l.id === canonicalText || l.name === canonicalText)?.id ??
        canonicalText;

      useTimelineStore.getState().updateArmLabel(
        selectedSegmentId,
        arm,
        labelText,
        canonicalLabel,
        canonicalText,
      );
    },
    [labels, segment, selectedSegmentId],
  );

  const isUnmappedLabel = useMemo(() => {
    if (!segment) return false;
    return !labels.some(
      (l) => l.id === segment.label || l.name === segment.label_text,
    );
  }, [segment, labels]);

  if (!segment) {
    return (
      <div className="flex flex-col items-center justify-center py-8 gap-2">
        <MousePointerClick className="size-6 text-muted-foreground opacity-40" />
        <p className="text-muted-foreground text-[12px] text-center">
          Select a segment to inspect
        </p>
      </div>
    );
  }

  const isAiGenerated = segment.source === "ai_ensemble";
  const isAiRegenerated = segment.source === "ai_regenerated";
  const isManuallyEdited =
    segment.source === "manual" && segment.confidence !== null;
  const hasCompositeConfidence = segment.confidence !== null;
  const confidenceBreakdown = segment.confidence_breakdown;

  const startTime =
    fps > 0 ? (segment.start_frame / fps).toFixed(1) : segment.start_frame;
  const endTime =
    fps > 0 ? (segment.end_frame / fps).toFixed(1) : segment.end_frame;

  return (
    <div className="min-w-0 flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <MousePointerClick className="size-3.5 text-muted-foreground" />
        <h3 className="text-[12px] font-medium text-muted-foreground uppercase tracking-wider">
          Segment Inspector
        </h3>
      </div>

      {isUnmappedLabel && segment.label_text && (
        <div className="min-w-0 flex items-start gap-2 bg-muted/40 rounded-lg px-3 py-2">
          <span
            className="mt-1 size-2.5 rounded-full shrink-0"
            style={{ backgroundColor: hashColor(segment.label_text) }}
          />
          <span className="min-w-0 flex-1 text-[12px] font-medium break-words">
            {segment.label_text}
          </span>
        </div>
      )}

      {isBimanual ? (
        <div className="flex flex-col gap-2">
          <span className="text-[11px] text-muted-foreground uppercase tracking-wider">
            Arm Labels
          </span>
          {armEntries.map(([arm, action]) => {
            const resolvedValue =
              labels.find((l) => l.id === action.label || l.name === action.label)?.id ??
              "";
            const armShort =
              arm === "left" ? "L" : arm === "right" ? "R" : arm === "single" ? "S" : arm;
            return (
              <div
                key={arm}
                className="min-w-0 rounded-lg border border-border/60 bg-muted/20 px-2.5 py-2"
              >
                <div className="flex min-w-0 items-center gap-1.5">
                  <span className="w-6 shrink-0 rounded-md bg-muted px-1 py-1 text-center text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
                    {armShort}
                  </span>
                  <div className="min-w-0 flex-1">
                    <LabelDropdown
                      labels={labels}
                      value={resolvedValue}
                      onChange={(labelId, labelText) =>
                        handleArmLabelChange(arm, labelId, labelText)
                      }
                    />
                  </div>
                </div>
                {!resolvedValue && (
                  <div className="pl-8 pt-1 text-[10px] text-muted-foreground truncate">
                    Unmapped: {action.label}
                  </div>
                )}
              </div>
            );
          })}
          <div className="min-w-0 text-[11px] text-muted-foreground">
            Canonical: <span className="text-foreground break-words">{segment.label_text}</span>
          </div>
        </div>
      ) : (
        <LabelDropdown
          labels={labels}
          value={
            labels.find((l) => l.id === segment.label || l.name === segment.label)?.id ??
            segment.label
          }
          onChange={handleLabelChange}
        />
      )}

      <div className="flex flex-wrap items-center gap-2">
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
        {hasCompositeConfidence && (
          <span className="font-mono text-[12px] text-muted-foreground" title="Composite segment confidence">
            Score {(segment.confidence! * 100).toFixed(0)}%
          </span>
        )}
      </div>

      {confidenceBreakdown && (
        <div className="rounded-lg border border-border/60 bg-muted/20 px-2.5 py-2 text-[11px] text-muted-foreground">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>B {(((confidenceBreakdown.components?.boundary ?? 0) as number) * 100).toFixed(0)}%</span>
            <span>A {(((confidenceBreakdown.components?.agreement ?? 0) as number) * 100).toFixed(0)}%</span>
            <span>S {(((confidenceBreakdown.components?.stability ?? 0) as number) * 100).toFixed(0)}%</span>
          </div>
          {(confidenceBreakdown.penalties?.boundary_tier ?? 0) > 0 && (
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>Tier -{(((confidenceBreakdown.penalties?.boundary_tier ?? 0) as number) * 100).toFixed(0)}%</span>
            </div>
          )}
        </div>
      )}

      <span className="text-[11px] text-muted-foreground break-words">
        {startTime}s &ndash; {endTime}s (frames {segment.start_frame}&ndash;
        {segment.end_frame})
      </span>

      {segment.arm_actions && Object.keys(segment.arm_actions).length > 0 && !isBimanual && (
        <div className="flex flex-col gap-1">
          {Object.entries(segment.arm_actions).map(([arm, action]) => (
            <div key={arm} className="min-w-0 flex items-center gap-2 text-[11px]">
              <span className="shrink-0 text-muted-foreground capitalize">{arm}:</span>
              <span className="min-w-0 flex-1 truncate">{action.label}</span>
            </div>
          ))}
        </div>
      )}

      {segment.needs_review && (
        <div className="min-w-0 flex items-center gap-2 bg-warning-soft rounded-lg px-3 py-2">
          <AlertTriangle className="size-4 text-warning shrink-0" />
          <span className="min-w-0 text-[12px] text-warning break-words">
            Low consensus &mdash; VLMs disagreed on this segment
          </span>
        </div>
      )}

      <Textarea
        value={segment.narration ?? ""}
        onChange={handleNarrationChange}
        placeholder="Add narration..."
        className={`w-full min-w-0 text-[13px] leading-relaxed min-h-[80px] resize-y ${
          isAiGenerated || isAiRegenerated
            ? "italic text-muted-foreground"
            : ""
        }`}
      />
    </div>
  );
}

// ─── Vocabulary Legend ───────────────────────────────────────────────────────

function VocabularyLegend({ labels }: { labels: VocabularyLabel[] }) {
  const segments = useTimelineStore((s) => s.segments);

  const { labelCounts, unmappedLabels } = useMemo(() => {
    const counts = new Map<string, number>();
    const vocabIds = new Set(labels.map((l) => l.id));
    const vocabNames = new Set(labels.map((l) => l.name));
    const unmapped = new Map<string, number>();

    for (const seg of segments) {
      const key = seg.label;
      counts.set(key, (counts.get(key) ?? 0) + 1);

      if (!vocabIds.has(seg.label) && !vocabNames.has(seg.label_text)) {
        const text = seg.label_text || seg.label;
        unmapped.set(text, (unmapped.get(text) ?? 0) + 1);
      }
    }

    return { labelCounts: counts, unmappedLabels: unmapped };
  }, [segments, labels]);

  if (labels.length === 0 && unmappedLabels.size === 0) return null;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <Palette className="size-3.5 text-muted-foreground" />
        <h3 className="text-[12px] font-medium text-muted-foreground uppercase tracking-wider">
          Vocabulary
        </h3>
      </div>

      <div className="flex flex-col gap-1">
        {labels.map((label) => {
          const count = labelCounts.get(label.id) ?? 0;
          return (
            <div key={label.id} className="flex items-center gap-2 py-0.5">
              <span
                className="size-2.5 rounded-full shrink-0"
                style={{ backgroundColor: label.color ?? "#bab0ac" }}
              />
              <span className="text-[12px] truncate flex-1">{label.name}</span>
              {count > 0 && (
                <span className="text-[11px] font-mono text-muted-foreground tabular-nums">
                  {count}
                </span>
              )}
            </div>
          );
        })}

        {Array.from(unmappedLabels.entries()).map(([text, count]) => (
          <div key={`unmapped-${text}`} className="flex items-center gap-2 py-0.5">
            <span
              className="size-2.5 rounded-full shrink-0"
              style={{ backgroundColor: hashColor(text) }}
            />
            <span className="text-[12px] truncate flex-1 italic">{text}</span>
            {count > 0 && (
              <span className="text-[11px] font-mono text-muted-foreground tabular-nums">
                {count}
              </span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

// ─── Episode Info Section ───────────────────────────────────────────────────

function EpisodeInfoSection() {
  const segments = useTimelineStore((s) => s.segments);
  const totalFrames = useTimelineStore((s) => s.totalFrames);
  const fps = useTimelineStore((s) => s.fps);

  const needsReviewCount = useMemo(
    () => segments.filter((s) => s.needs_review).length,
    [segments],
  );

  const duration = fps > 0 ? (totalFrames / fps).toFixed(1) : "\u2014";

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <Info className="size-3.5 text-muted-foreground" />
        <h3 className="text-[12px] font-medium text-muted-foreground uppercase tracking-wider">
          Episode Info
        </h3>
      </div>

      <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12px]">
        <span className="text-muted-foreground">Duration</span>
        <span className="font-mono tabular-nums">{duration}s</span>

        <span className="text-muted-foreground">Total Frames</span>
        <span className="font-mono tabular-nums">{totalFrames}</span>

        <span className="text-muted-foreground">FPS</span>
        <span className="font-mono tabular-nums">{fps}</span>

        <span className="text-muted-foreground">Segments</span>
        <span className="font-mono tabular-nums">{segments.length}</span>

        {needsReviewCount > 0 && (
          <>
            <span className="text-warning">Needs Review</span>
            <span className="font-mono tabular-nums text-warning">
              {needsReviewCount}
            </span>
          </>
        )}
      </div>
    </div>
  );
}
