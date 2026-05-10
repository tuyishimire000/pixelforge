import type { EditorSegment } from "@/stores/timeline-store";

type ArmAction = { label: string };
type ArmActionMap = Record<string, ArmAction>;

function isConcreteLabel(label: string | null | undefined): boolean {
  const value = (label ?? "").trim().toLowerCase();
  return value !== "" && value !== "other";
}

export function deriveCanonicalLabelFromArmActions(
  armActions: ArmActionMap | undefined,
): string {
  if (!armActions || Object.keys(armActions).length === 0) return "other";

  const left = armActions.left?.label ?? "";
  const right = armActions.right?.label ?? "";

  if (isConcreteLabel(left) && isConcreteLabel(right) && left !== right) {
    return `${left} + ${right}`;
  }

  const concrete = Object.values(armActions)
    .filter((action) => isConcreteLabel(action.label));

  if (concrete.length > 0) return concrete[0]!.label;

  return "other";
}

export function getSegmentDisplayLabel(segment: EditorSegment): string {
  const fromArms = deriveCanonicalLabelFromArmActions(segment.arm_actions);
  if (isConcreteLabel(fromArms)) return fromArms;
  if (isConcreteLabel(segment.label_text)) return segment.label_text;
  if (isConcreteLabel(segment.label)) return segment.label;
  return "other";
}
