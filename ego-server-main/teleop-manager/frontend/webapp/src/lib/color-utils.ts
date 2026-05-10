// Deterministic color generation from arbitrary strings.
//
// Used as a fallback when a segment label doesn't match any vocabulary entry
// (e.g. free-text labels from the semantic consensus engine).

/**
 * Generate a stable HSL color from a string hash.
 *
 * Produces visually distinct, muted colors suitable for timeline segment
 * backgrounds. The same input always returns the same color.
 */
export function hashColor(text: string): string {
  let hash = 0;
  for (let i = 0; i < text.length; i++) {
    hash = text.charCodeAt(i) + ((hash << 5) - hash);
    hash |= 0; // Convert to 32-bit integer
  }

  const hue = ((hash >>> 0) % 360);
  const saturation = 45 + ((hash >>> 8) % 20); // 45-65%
  const lightness = 50 + ((hash >>> 16) % 15);  // 50-65%

  return `hsl(${hue}, ${saturation}%, ${lightness}%)`;
}
