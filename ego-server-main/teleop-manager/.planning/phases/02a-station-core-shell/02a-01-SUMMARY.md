---
phase: 02a-station-core-shell
plan: 01
subsystem: ui
tags: [shadcn, tailwindcss-v4, verlet, oklch, theme, dark-mode, fontsource, tauri]

# Dependency graph
requires:
  - phase: 01-api-cleanup
    provides: stable API schema before station UI work
provides:
  - Verlet design system with OKLCH theme tokens (light + dark)
  - ThemeProvider with localStorage persistence
  - ModeToggle component (light/dark/system)
  - shadcn base components (button, card, badge, alert, dropdown-menu, tooltip)
  - cn() utility for class merging
  - Path alias @ -> ./src in Vite and TypeScript
  - Tauri window configured 1280x800 with CSP
affects: [02a-02, 02a-03, 02a-04, 02a-05, 02a-06, 02a-07, 02a-08]

# Tech tracking
tech-stack:
  added: [class-variance-authority, clsx, tailwind-merge, tw-animate-css, zustand, lucide-react, radix-ui, "@fontsource-variable/dm-sans", "@fontsource/dm-serif-display", "@fontsource-variable/jetbrains-mono"]
  patterns: [tailwind-v4-theme-inline, oklch-color-tokens, custom-variant-dark, vite-theme-provider, shadcn-new-york-style]

key-files:
  created:
    - station/src/App.css
    - station/src/components/theme-provider.tsx
    - station/src/components/mode-toggle.tsx
    - station/src/lib/utils.ts
    - station/components.json
    - station/src/components/ui/button.tsx
    - station/src/components/ui/card.tsx
    - station/src/components/ui/badge.tsx
    - station/src/components/ui/alert.tsx
    - station/src/components/ui/dropdown-menu.tsx
    - station/src/components/ui/tooltip.tsx
  modified:
    - station/package.json
    - station/vite.config.ts
    - station/tsconfig.json
    - station/src/App.tsx
    - station/src/main.tsx
    - station/src-tauri/tauri.conf.json

key-decisions:
  - "Verlet registry URL unavailable; using standard shadcn components as fallback (can swap to @verlet registry later)"
  - "DM Serif Display uses static @fontsource package (not variable) since only weight 400 exists"
  - "CSP includes unsafe-inline for style-src to support Verlet body::before gradient in Tauri"

patterns-established:
  - "Tailwind v4 CSS-first theming: @custom-variant dark + @theme inline + :root/:dark CSS variables"
  - "Vite ThemeProvider: React Context + localStorage + classList toggling (not next-themes)"
  - "shadcn component installation: bunx shadcn@latest add <component> into src/components/ui/"
  - "Path alias @/ -> src/ configured in both vite.config.ts and tsconfig.json"

# Metrics
duration: 4min
completed: 2026-02-06
---

# Phase 2a Plan 01: Verlet Design System Setup Summary

**Verlet OKLCH theme tokens, DM Sans/Serif/Mono fonts, shadcn components, and persistent dark mode via Vite ThemeProvider in Tailwind v4**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-06T16:17:21Z
- **Completed:** 2026-02-06T16:21:32Z
- **Tasks:** 2
- **Files modified:** 17

## Accomplishments
- Replaced daisyUI with shadcn/ui (new-york style) with 6 base components installed
- Configured full Verlet OKLCH color system with light and dark theme tokens, status colors, and glass morphism variables
- Loaded DM Sans Variable, DM Serif Display, and JetBrains Mono Variable via @fontsource packages
- Implemented ThemeProvider with localStorage persistence and ModeToggle dropdown
- Set up Tailwind v4 CSS-first theming with @custom-variant dark, @theme inline, and body::before pink gradient
- Configured Tauri window to 1280x800 with proper CSP for fonts and inline styles

## Task Commits

Each task was committed atomically:

1. **Task 1: Install dependencies, configure shadcn, set up build tooling** - `1e5ec08` (feat)
2. **Task 2: Implement Verlet theme CSS, ThemeProvider, ModeToggle, and App shell** - `47d5c3f` (feat)

## Files Created/Modified
- `station/src/App.css` - Verlet OKLCH theme tokens, @fontsource imports, @custom-variant dark, @theme inline, body::before gradient
- `station/src/components/theme-provider.tsx` - React Context ThemeProvider with localStorage persistence
- `station/src/components/mode-toggle.tsx` - Light/dark/system dropdown using shadcn Button + DropdownMenu
- `station/src/lib/utils.ts` - cn() utility combining clsx + tailwind-merge
- `station/components.json` - shadcn configuration (new-york style, Vite, path aliases)
- `station/src/components/ui/button.tsx` - shadcn Button with cva variants
- `station/src/components/ui/card.tsx` - shadcn Card, CardHeader, CardTitle, CardContent, etc.
- `station/src/components/ui/badge.tsx` - shadcn Badge with variant support
- `station/src/components/ui/alert.tsx` - shadcn Alert component
- `station/src/components/ui/dropdown-menu.tsx` - shadcn DropdownMenu (Radix-based)
- `station/src/components/ui/tooltip.tsx` - shadcn Tooltip component
- `station/src/App.tsx` - App shell with header, ModeToggle, Card placeholder, font showcase
- `station/src/main.tsx` - ThemeProvider wrapping with storageKey "teleop-station-theme"
- `station/vite.config.ts` - Added @ path alias, converted to standard defineConfig
- `station/tsconfig.json` - Added baseUrl and paths for @/* alias
- `station/package.json` - Updated dependencies (removed daisyui, added shadcn stack)
- `station/src-tauri/tauri.conf.json` - Window 1280x800, minWidth/minHeight, CSP with font-src

## Decisions Made
- **Standard shadcn as fallback for Verlet registry:** The Verlet registry URL could not be discovered (network unreachable). Installed standard shadcn components instead. The components.json is structured to add `registries.@verlet` later when the URL is available.
- **Static @fontsource/dm-serif-display:** DM Serif Display only has weight 400 -- the variable font package offers no benefit. Used static package per research guidance.
- **CSP with unsafe-inline for style-src:** Required for the Verlet body::before pseudo-element gradient to render in Tauri's webview. Acceptable for a local-only desktop app.

## Deviations from Plan

None - plan executed exactly as written. The Verlet registry fallback was anticipated in the plan task description.

## Issues Encountered

- Verlet registry URL could not be resolved (all tested patterns -- ui.verlet.dev, verlet.dev, registry.verlet.dev -- returned connection errors). This was anticipated by the plan as a possible scenario. Standard shadcn components are functionally equivalent; the @verlet registry adds custom styling tweaks that can be layered on later.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Design system is fully operational: all subsequent UI components can use Verlet theme tokens, shadcn components, and the cn() utility
- ThemeProvider is wired and persists across sessions
- Build passes cleanly (tsc + vite build) with all fonts bundled
- Ready for Plan 02a-02 (Zustand state architecture and Tauri command bridge)

## Self-Check: PASSED

---
*Phase: 02a-station-core-shell*
*Completed: 2026-02-06*
