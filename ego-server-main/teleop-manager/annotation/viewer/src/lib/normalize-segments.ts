// Normalize pipeline segment format to editor segment format.
//
// The pipeline outputs segments with fields like `label`, `label_text`,
// `confidence`, `arm_actions`, `narrator_vlm`, etc. The editor expects
// the standard `EditorSegment` shape.

import type { VocabularyLabel } from "@/lib/types";
import type { EditorSegment } from "@/stores/timeline-store";
import { deriveCanonicalLabelFromArmActions } from "@/lib/segment-label";

/**
 * Normalize raw annotation segments (from ensemble pipeline or manual creation)
 * into the EditorSegment format used by the timeline store.
 *
 * Handles both pipeline format and standard AnnotationSegment format.
 */
export function normalizeSegments(
  raw: unknown[],
  vocabularyLabels: VocabularyLabel[],
): EditorSegment[] {
  const labelMapById = new Map(vocabularyLabels.map((l) => [l.id, l]));
  const labelMapByName = new Map(vocabularyLabels.map((l) => [l.name, l]));

  return raw.map((item) => {
    const seg = item as Record<string, unknown>;

    const armActions = (seg.arm_actions as Record<
      string,
      { label: string; confidence: number }
    > | undefined) ?? undefined;

    const canonicalArmLabel = deriveCanonicalLabelFromArmActions(armActions);
    const rawLabel =
      canonicalArmLabel !== "other" ? canonicalArmLabel : ((seg.label as string) || "");

    // Look up by ID first, then by name (some older data stores label names)
    const vocabLabel =
      labelMapById.get(rawLabel) ||
      labelMapByName.get(rawLabel) ||
      labelMapByName.get(seg.label_text as string);

    const labelId = vocabLabel?.id || rawLabel || "other";

    const labelText =
      (canonicalArmLabel !== "other" ? canonicalArmLabel : null) ||
      (seg.label_text as string) ||
      vocabLabel?.name ||
      rawLabel ||
      labelId;

    const confidence =
      typeof seg.confidence === "number" ? seg.confidence : null;

    const confidenceBreakdown =
      seg.confidence_breakdown &&
      typeof seg.confidence_breakdown === "object" &&
      !Array.isArray(seg.confidence_breakdown)
        ? (seg.confidence_breakdown as EditorSegment["confidence_breakdown"])
        : null;

    const boundaryTierStart = (seg.boundary_tier_start as string | null) ?? null;
    const boundaryTierEnd = (seg.boundary_tier_end as string | null) ?? null;
    const needsReviewFromBoundary =
      boundaryTierStart === "candidate" ||
      boundaryTierStart === "weak" ||
      boundaryTierEnd === "candidate" ||
      boundaryTierEnd === "weak";
    const needsReview =
      typeof seg.needs_review === "boolean"
        ? seg.needs_review
        : needsReviewFromBoundary;

    return {
      id: (seg.id as string) || crypto.randomUUID(),
      start_frame: (seg.start_frame as number) ?? 0,
      end_frame: (seg.end_frame as number) ?? 0,
      label: labelId,
      label_text: labelText,
      narration: (seg.narration as string | null) ?? null,
      confidence,
      confidence_breakdown: confidenceBreakdown,
      source: (seg.source as string) || "ai_ensemble",
      needs_review: needsReview,
      boundary_tier_start: boundaryTierStart,
      boundary_tier_end: boundaryTierEnd,
      group: vocabLabel?.group ?? (seg.group as string | null) ?? null,
      arm_actions: armActions,
      // Treat left/right label differences as normal bimanual behavior.
      arm_disagreement: false,
    };
  });
}
