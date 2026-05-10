---
phase: 06-manager-dashboard
plan: 02
subsystem: ui
tags: [react, tailwind-v4, shadcn, verlet, bun, tanstack, design-system]

# Dependency graph
requires:
  - phase: 02a-station-core-shell
    provides: Verlet design system CSS tokens in station/src/App.css
provides:
  - Bun SPA webapp with Verlet design system matching station app
  - 22 shadcn UI components installed and building
  - ThemeProvider with dark/light/system toggle and localStorage persistence
  - TanStack Query, Table, and Router dependencies available
  - Font imports for DM Sans, DM Serif Display, JetBrains Mono
affects: [06-03, 06-04, 06-05, 06-06, 06-07, 06-08, 06-09, 06-10, 06-11, 06-12]

# Tech tracking
tech-stack:
  added: ["@tanstack/react-query", "@tanstack/react-table", "@tanstack/react-router", "nuqs", "sonner", "@fontsource-variable/dm-sans", "@fontsource/dm-serif-display", "@fontsource-variable/jetbrains-mono", "radix-ui"]
  patterns: ["Verlet CSS token system", "Custom ThemeProvider (no next-themes)", "shadcn @verlet registry with default fallback"]

key-files:
  created:
    - webapp/styles/globals.css
    - webapp/components.json
    - webapp/src/providers/theme-provider.tsx
    - webapp/src/components/ui/*.tsx (22 components)
    - webapp/src/hooks/use-mobile.ts
    - webapp/src/components/sidebar.tsx
    - webapp/src/components/sidebar-item.tsx
  modified:
    - webapp/package.json
    - webapp/src/App.tsx
    - webapp/src/index.html
    - webapp/src/index.css

key-decisions:
  - "Custom ThemeProvider instead of next-themes (Bun SPA, not Next.js)"
  - "Sidebar CSS tokens adapted to Verlet palette instead of generic hsl values"
  - "Components not in @verlet registry installed from default shadcn registry as fallback"
  - "Inline script in index.html prevents theme flash on page load"
  - "Removed Bun logo background animation in favor of Verlet pink radial gradient"

patterns-established:
  - "ThemeProvider: import from @/providers/theme-provider, useTheme() hook for theme state"
  - "shadcn components: install from @verlet/ first, fall back to default if not available"
  - "CSS must be restored after shadcn CLI runs (it corrupts custom CSS with duplicate @apply lines)"

# Metrics
duration: 6min
completed: 2026-02-09
---

# Phase 6 Plan 02: Webapp Design System Summary

**Verlet design system with 22 shadcn components, Tailwind v4, TanStack deps, and dark/light theme toggle in Bun SPA**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-09T01:51:08Z
- **Completed:** 2026-02-09T01:57:47Z
- **Tasks:** 2
- **Files modified:** 33

## Accomplishments
- Installed TanStack Query, Table, Router plus fonts and utility libraries
- Copied exact Verlet CSS tokens from station app for design consistency
- Installed 22 shadcn UI components (badge, table, dialog, sidebar, tabs, sheet, dropdown-menu, alert, avatar, scroll-area, etc.)
- Created ThemeProvider with system/light/dark toggle and localStorage persistence
- Added theme flash prevention via inline script in index.html

## Task Commits

Each task was committed atomically:

1. **Task 1: Add missing dependencies** - `d873776` (chore)
2. **Task 2: Verlet design system, shadcn components, theme setup** - `dbc8879` (feat)

## Files Created/Modified
- `webapp/package.json` - Added TanStack, font, and utility dependencies
- `webapp/styles/globals.css` - Verlet CSS tokens (identical to station app) with sidebar additions
- `webapp/components.json` - shadcn config with @verlet registry
- `webapp/src/providers/theme-provider.tsx` - ThemeProvider context with localStorage persistence
- `webapp/src/App.tsx` - Font imports, ThemeProvider wrapper, theme toggle button
- `webapp/src/index.html` - Inline theme flash prevention script
- `webapp/src/index.css` - Cleaned up to import globals.css, removed Bun animation
- `webapp/src/components/ui/*.tsx` - 22 shadcn component files
- `webapp/src/components/sidebar.tsx` - Verlet sidebar component
- `webapp/src/components/sidebar-item.tsx` - Verlet sidebar item component
- `webapp/src/hooks/use-mobile.ts` - Mobile breakpoint detection hook

## Decisions Made
- **Custom ThemeProvider over next-themes:** next-themes is designed for Next.js; our Bun SPA needs a simple React context that toggles `.dark` class and uses localStorage
- **Sidebar tokens adapted to Verlet:** shadcn sidebar component injects generic hsl sidebar CSS vars; replaced with Verlet-matching values (#f0f0f2 light, rgba(14,14,18,0.9) dark)
- **@verlet fallback strategy:** Components not in @verlet registry (sheet, skeleton, breadcrumb, progress, alert, scroll-area, avatar, sonner) installed from default shadcn registry
- **Sonner component patched:** Replaced next-themes import with custom ThemeProvider import

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Fixed shadcn CLI corrupting globals.css**
- **Found during:** Task 2 (component installation)
- **Issue:** shadcn CLI appends duplicate `@apply:` lines, broken `--glass-blur: var(----glass-blur)`, and extra `@layer base` blocks each time a component is installed
- **Fix:** Saved CSS backup before installs, restored and merged sidebar tokens manually after all components installed
- **Files modified:** webapp/styles/globals.css
- **Verification:** Build passes, CSS has correct Verlet tokens
- **Committed in:** dbc8879

**2. [Rule 2 - Missing Critical] Replaced next-themes in sonner component**
- **Found during:** Task 2 (post-install review)
- **Issue:** shadcn's sonner component imports useTheme from next-themes, which is a Next.js-only package
- **Fix:** Changed import to use our custom ThemeProvider's useTheme hook, adapted destructuring from `{ theme }` to `{ resolvedTheme: theme }`, removed next-themes dependency
- **Files modified:** webapp/src/components/ui/sonner.tsx, webapp/package.json
- **Verification:** Build passes without next-themes dependency
- **Committed in:** dbc8879

---

**Total deviations:** 2 auto-fixed (1 bug, 1 missing critical)
**Impact on plan:** Both fixes essential for correct operation. No scope creep.

## Issues Encountered
- Several @verlet registry components (sheet, skeleton, breadcrumb, progress, alert, scroll-area, avatar, sonner) returned 404. Fell back to default shadcn registry for these. Visual styling will still match via Verlet CSS tokens.
- shadcn CLI corrupts globals.css on every install (adds duplicate @apply lines, broken var references). Required manual CSS restoration after each batch.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- All 22 shadcn components available for dashboard UI construction
- TanStack Query ready for API data fetching in plan 06-03+
- TanStack Router ready for dashboard routing setup
- ThemeProvider ready for dark/light mode across all pages
- Verlet design system tokens identical to station app

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
