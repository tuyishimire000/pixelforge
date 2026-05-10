export interface WristCameraResolution {
  left: string | null;
  right: string | null;
  source: string;
}

function tokens(name: string): Set<string> {
  return new Set(
    name
      .toLowerCase()
      .split(/[^a-z0-9]+/g)
      .filter(Boolean),
  );
}

function score(name: string, side: "left" | "right"): number {
  const t = tokens(name);
  let s = 0;
  if (side === "left" && (t.has("left") || t.has("l") || t.has("lh"))) s += 3;
  if (side === "right" && (t.has("right") || t.has("r") || t.has("rh"))) s += 3;
  if (["wrist", "hand", "gripper", "ee", "end", "effector"].some((k) => t.has(k))) s += 4;
  if (["cam", "camera", "observation", "images"].some((k) => t.has(k))) s += 1;
  if (["high", "low", "env", "overhead", "front", "top"].some((k) => t.has(k))) s -= 2;
  return s;
}

function best(
  names: string[],
  side: "left" | "right",
  used: Set<string>,
): string | null {
  let bestName: string | null = null;
  let bestScore = -999;
  for (const name of names) {
    if (used.has(name)) continue;
    const s = score(name, side);
    if (s > bestScore) {
      bestScore = s;
      bestName = name;
    }
  }
  if (bestScore < 4) return null;
  return bestName;
}

export function resolveWristCameras(
  cameraNames: string[],
  opts?: {
    leftName?: string | null;
    rightName?: string | null;
    autoDetect?: boolean;
  },
): WristCameraResolution {
  const names = (cameraNames || []).filter(Boolean);
  const byNorm = new Map(names.map((n) => [n.toLowerCase(), n] as const));
  let left = opts?.leftName ? byNorm.get(opts.leftName.toLowerCase()) ?? null : null;
  let right = opts?.rightName ? byNorm.get(opts.rightName.toLowerCase()) ?? null : null;
  const source: string[] = [];
  if (left) source.push("left_manual");
  if (right) source.push("right_manual");

  const autoDetect = opts?.autoDetect ?? true;
  if (autoDetect) {
    const used = new Set<string>([left, right].filter(Boolean) as string[]);
    if (!left) {
      left = best(names, "left", used);
      if (left) {
        used.add(left);
        source.push("left_auto");
      }
    }
    if (!right) {
      right = best(names, "right", used);
      if (right) source.push("right_auto");
    }
  }

  return {
    left,
    right,
    source: source.length > 0 ? source.join("+") : "none",
  };
}
