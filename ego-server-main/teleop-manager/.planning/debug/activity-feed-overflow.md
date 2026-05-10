---
status: diagnosed
trigger: "Investigate: Activity feed on the dashboard overview page overflows its container and doesn't scroll. User reports it \"looks bad\"."
created: 2026-02-10T00:00:00Z
updated: 2026-02-10T00:07:00Z
---

## Current Focus

hypothesis: Activity feed container missing overflow/scroll constraints
test: examine activity-feed.tsx and overview.tsx layout structure
expecting: find missing max-height or overflow-y-auto on feed container
next_action: read both files to analyze layout and CSS classes

## Symptoms

expected: Activity feed should scroll within its container when content overflows
actual: Activity feed overflows container and doesn't scroll, "looks bad"
errors: none reported (visual layout issue)
reproduction: view dashboard overview page with activity feed
started: unknown (user report)

## Eliminated

## Evidence

- timestamp: 2026-02-10T00:01:00Z
  checked: activity-feed.tsx component structure
  found: ScrollArea component on line 105 has max-h-[480px] constraint
  implication: the ScrollArea itself has height limit, but viewport may not be correctly constrained

- timestamp: 2026-02-10T00:02:00Z
  checked: scroll-area.tsx UI component implementation
  found: ScrollAreaPrimitive.Viewport has "size-full" class (width/height 100%)
  implication: viewport inherits parent size, relies on parent having explicit dimensions

- timestamp: 2026-02-10T00:03:00Z
  checked: Card component structure in overview.tsx
  found: Card uses "flex flex-col gap-6", CardContent just adds "px-6" padding
  implication: Card and CardContent have no height constraints, can grow indefinitely

- timestamp: 2026-02-10T00:04:00Z
  checked: relationship between ScrollArea max-h and parent container
  found: ScrollArea has max-h-[480px] but parent CardContent has no height constraint
  implication: max-height alone doesn't trigger scrolling without proper overflow handling

- timestamp: 2026-02-10T00:05:00Z
  checked: other ScrollArea usages in codebase for comparison
  found: bulk-assign-view.tsx uses "h-[480px]" (fixed height), task-detail-panel.tsx uses "flex-1", user-detail-panel.tsx uses "h-[calc(100vh-480px)]", station-detail-panel.tsx uses "h-[calc(100vh-280px)]"
  implication: all other usages use explicit height (h-[...]), not max-height (max-h-[...])

- timestamp: 2026-02-10T00:06:00Z
  checked: difference between h-[480px] vs max-h-[480px]
  found: activity-feed.tsx line 105 uses "max-h-[480px]" while bulk-assign-view.tsx line 150 uses "h-[480px]"
  implication: max-height doesn't establish a containing block height for ScrollArea viewport to scroll within; needs explicit height

## Resolution

root_cause: ScrollArea component requires explicit height (h-[...]) not max-height (max-h-[...]). Line 105 in webapp/src/components/dashboard/activity-feed.tsx uses "max-h-[480px]" which doesn't establish a containing block for the ScrollArea viewport to scroll within. Without explicit height, the ScrollArea expands to fit all content and never scrolls.

fix: Change line 105 from `<ScrollArea className="max-h-[480px]">` to `<ScrollArea className="h-[480px]">`. This matches the pattern used in bulk-assign-view.tsx line 150 and other working ScrollArea instances throughout the codebase.

verification: Load dashboard overview page, verify activity feed container stays at 480px height and scrolls when content exceeds that height (instead of expanding indefinitely).

files_changed: [webapp/src/components/dashboard/activity-feed.tsx]
