---
phase: 02a-station-core-shell
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - station/package.json
  - station/vite.config.ts
  - station/tsconfig.json
  - station/src/App.css
  - station/src/App.tsx
  - station/src/main.tsx
  - station/src/lib/utils.ts
  - station/src/components/theme-provider.tsx
  - station/src/components/mode-toggle.tsx
  - station/src-tauri/tauri.conf.json
  - station/components.json
autonomous: true

must_haves:
  truths:
    - "Verlet design system renders with frosted-glass aesthetic and pink accent gradient"
    - "Light/dark theme toggle works and persists across page refresh"
    - "DM Sans, DM Serif Display, and JetBrains Mono fonts render correctly"
    - "shadcn components install from @verlet registry and render correctly"
  artifacts:
    - path: "station/src/App.css"
      provides: "Verlet theme tokens, font imports, dark mode variant, body::before gradient"
      contains: "@custom-variant dark"
    - path: "station/src/components/theme-provider.tsx"
      provides: "Vite-native ThemeProvider with localStorage persistence"
      exports: ["ThemeProvider", "useTheme"]
    - path: "station/src/components/mode-toggle.tsx"
      provides: "Light/dark/system theme dropdown toggle"
    - path: "station/src/lib/utils.ts"
      provides: "cn() utility for shadcn class merging"
      exports: ["cn"]
    - path: "station/components.json"
      provides: "shadcn config with @verlet registry"
      contains: "registries"
  key_links:
    - from: "station/src/App.tsx"
      to: "station/src/components/theme-provider.tsx"
      via: "ThemeProvider wrapping"
      pattern: "<ThemeProvider"
    - from: "station/src/App.css"
      to: "Tailwind v4"
      via: "@theme inline directive"
      pattern: "@theme inline"
    - from: "station/vite.config.ts"
      to: "src/"
      via: "resolve.alias @"
      pattern: 'alias.*"@"'
---

<objective>
Set up the Verlet design system in the Tauri station app, replacing daisyUI with shadcn + Verlet registry, configuring Tailwind v4 theme tokens, loading Verlet fonts via @fontsource, and implementing the Vite ThemeProvider for persistent light/dark mode.

Purpose: Establish the visual foundation that all subsequent UI components build on. Without this, no component can render with the correct Verlet aesthetic.
Output: A working Tauri app shell with Verlet design system, theme toggle, correct fonts, and frosted-glass styling.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/phases/02a-station-core-shell/02a-RESEARCH.md

@station/package.json
@station/vite.config.ts
@station/tsconfig.json
@station/src/App.css
@station/src/App.tsx
@station/src/main.tsx
@station/src-tauri/tauri.conf.json
@station/src-tauri/capabilities/default.json
</context>

<tasks>

<task type="auto">
  <name>Task 1: Install dependencies, configure shadcn + Verlet registry, set up build tooling</name>
  <files>
    station/package.json
    station/vite.config.ts
    station/tsconfig.json
    station/components.json
    station/src/lib/utils.ts
    station/src-tauri/tauri.conf.json
  </files>
  <action>
    From the `station/` directory:

    1. Remove daisyUI: `bun remove daisyui`

    2. Install shadcn dependencies: `bun add class-variance-authority clsx tailwind-merge`

    3. Install animation CSS (Tailwind v4 replacement for tailwindcss-animate): `bun add -D tw-animate-css @types/node`

    4. Install Verlet fonts:
       `bun add @fontsource-variable/dm-sans @fontsource/dm-serif-display @fontsource-variable/jetbrains-mono`

    5. Install zustand (needed by stores in Plan 02, but install now to avoid build issues):
       `bun add zustand`

    6. Install lucide-react if not already present: `bun add lucide-react`

    7. Update `vite.config.ts` to add the `@` path alias:
       - Import `path` from "path"
       - Add `resolve: { alias: { "@": path.resolve(__dirname, "./src") } }` inside defineConfig
       - Change from `async () => ({...})` to standard `{...}` format (cleaner)
       - Keep all existing Tauri-specific settings (clearScreen, server port 1420, etc.)

    8. Update `tsconfig.json` to add path alias:
       - Add `"baseUrl": "."` and `"paths": { "@/*": ["./src/*"] }` inside compilerOptions

    9. Initialize shadcn: `bunx shadcn@latest init`
       - If it creates a components.json, edit it. If not, create it manually.
       - The components.json MUST have:
         - `"style": "new-york"`
         - `"rsc": false` (NOT a Next.js app)
         - `"tsx": true`
         - `"tailwind.css": "src/App.css"`
         - `"aliases.components": "@/components"`, `"aliases.utils": "@/lib/utils"`, `"aliases.ui": "@/components/ui"`
         - `"iconLibrary": "lucide"`
         - `"registries"` object with `"@verlet"` entry pointing to the Verlet registry URL
       - To discover the Verlet registry URL: Try `bunx shadcn@latest add @verlet/button` and observe what URL it fetches. If the Verlet MCP tool is available, query it. As a fallback, try the URL pattern `https://ui.verlet.dev/r` or similar common registry patterns. If the registry URL cannot be discovered, proceed with standard shadcn components (button, card, badge, alert, switch, progress, separator, tabs, dropdown-menu, tooltip, dialog) and document the registry URL as a TODO.

    10. Install shadcn base components needed for the app:
        `bunx shadcn@latest add button card badge alert dropdown-menu tooltip`
        If @verlet registry is configured: `bunx shadcn@latest add @verlet/button @verlet/card @verlet/badge @verlet/alert @verlet/dropdown-menu @verlet/tooltip`

    11. Create `src/lib/utils.ts` with the cn() utility:
        ```typescript
        import { type ClassValue, clsx } from "clsx"
        import { twMerge } from "tailwind-merge"

        export function cn(...inputs: ClassValue[]) {
          return twMerge(clsx(inputs))
        }
        ```

    12. Update `station/src-tauri/tauri.conf.json`:
        - Change window title to "Teleop Station"
        - Change width to 1280, height to 800
        - Add minWidth: 1024, minHeight: 700
        - Set CSP: `"default-src 'self'; img-src 'self' asset: http://asset.localhost blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:"`

    IMPORTANT: Do NOT use `@plugin "daisyui"` anywhere. The old App.css has this and it must be removed entirely in Task 2.
  </action>
  <verify>
    - `bun run build` completes without errors (TypeScript compilation + Vite build)
    - `ls station/src/components/ui/` shows installed shadcn components
    - `cat station/components.json` shows valid shadcn configuration
    - `cat station/src/lib/utils.ts` contains cn() export
    - `cat station/vite.config.ts` contains resolve.alias for "@"
    - `cat station/tsconfig.json` contains paths for "@/*"
  </verify>
  <done>
    shadcn installed with Verlet registry (or standard shadcn as fallback), path aliases configured in both Vite and TypeScript, base UI components installed, tauri.conf.json updated with correct window size and CSP, cn() utility available.
  </done>
</task>

<task type="auto">
  <name>Task 2: Implement Verlet theme CSS, ThemeProvider, ModeToggle, and wire App shell</name>
  <files>
    station/src/App.css
    station/src/components/theme-provider.tsx
    station/src/components/mode-toggle.tsx
    station/src/App.tsx
    station/src/main.tsx
  </files>
  <action>
    1. Rewrite `src/App.css` completely (remove ALL daisyUI references). The new CSS must contain, in this exact order:
       a. `@import "tailwindcss";`
       b. `@import "tw-animate-css";`
       c. `@import "@fontsource-variable/dm-sans";`
       d. `@import "@fontsource/dm-serif-display";`
       e. `@import "@fontsource-variable/jetbrains-mono";`
       f. `@custom-variant dark (&:is(.dark *));` -- CRITICAL: Without this, dark: utilities do nothing in Tailwind v4
       g. `:root { ... }` block with all Verlet light theme tokens (use the exact OKLCH values from the research document Pattern 3)
       h. `.dark { ... }` block with all Verlet dark theme tokens
       i. `@theme inline { ... }` block mapping CSS variables to Tailwind theme tokens, including:
          - All color-* mappings (background, foreground, card, primary, secondary, muted, accent, destructive, border, input, ring, highlight, success, warning, info)
          - Radius tokens (sm, md, lg, xl)
          - Font tokens: `--font-sans: 'DM Sans Variable', sans-serif;` `--font-serif: 'DM Serif Display', serif;` `--font-mono: 'JetBrains Mono Variable', monospace;`
       j. `@layer base { ... }` with:
          - `* { @apply border-border; }`
          - `body { @apply bg-background text-foreground; font-size: 14px; }`
          - `body::before { ... }` Verlet mandatory pink radial gradient (fixed, inset: 0, z-index: -1, pointer-events: none)

    2. Create `src/components/theme-provider.tsx` -- Use the exact shadcn Vite ThemeProvider pattern from the research document (Pattern 4). This uses React Context + localStorage + classList toggling. Export both `ThemeProvider` and `useTheme`.

    3. Create `src/components/mode-toggle.tsx` -- Light/dark/system dropdown using shadcn Button + DropdownMenu + lucide Sun/Moon icons. Use the exact pattern from research (ModeToggle Component section). Import from `@/components/ui/button` and `@/components/ui/dropdown-menu`.

    4. Rewrite `src/App.tsx`:
       - Remove ALL demo greet code
       - Import and render `ModeToggle` in the top-right corner
       - Render a placeholder layout showing the app works:
         - Header bar with "Teleop Station" title (font-serif for the title) and ModeToggle
         - Main content area with a centered card showing "Station Core Shell" and "Phase 2a" text using Verlet styling
         - Use shadcn Card component with glass morphism: `backdrop-blur-sm bg-card` class
       - Import App.css

    5. Update `src/main.tsx`:
       - Wrap `<App />` with `<ThemeProvider defaultTheme="system" storageKey="teleop-station-theme">`
       - Keep React.StrictMode

    CRITICAL CHECKS:
    - The `@custom-variant dark (&:is(.dark *));` MUST be present or dark mode silently fails
    - Font names must be exact: 'DM Sans Variable' (not 'DM Sans'), 'DM Serif Display', 'JetBrains Mono Variable'
    - The body::before gradient uses oklch(0.65 0.25 350 / 0.08) for the pink accent
  </action>
  <verify>
    - `bun run build` completes without errors
    - `grep "@custom-variant dark" station/src/App.css` returns a match (dark mode will work)
    - `grep "DM Sans Variable" station/src/App.css` returns a match (fonts configured)
    - `grep "body::before" station/src/App.css` returns a match (gradient present)
    - `grep "ThemeProvider" station/src/main.tsx` returns a match (provider wired)
    - `grep "ModeToggle" station/src/App.tsx` returns a match (toggle rendered)
    - No references to daisyUI remain: `grep -r "daisyui\|daisyUI\|data-theme" station/src/` returns nothing
  </verify>
  <done>
    Verlet design system fully configured: OKLCH theme tokens in CSS, @custom-variant dark for Tailwind v4, three Verlet fonts loading via @fontsource, ThemeProvider persisting theme to localStorage, ModeToggle dropdown in header, frosted-glass body gradient, app shell renders with correct Verlet aesthetic. Build passes.
  </done>
</task>

</tasks>

<verification>
1. Run `cd station && bun run build` -- must complete with zero errors
2. Verify no daisyUI references remain in source: `grep -r "daisyui\|@plugin.*daisyui" station/src/`
3. Verify theme CSS has all required elements: @custom-variant dark, @theme inline, :root tokens, .dark tokens, body::before gradient
4. Verify fonts configured: grep for 'DM Sans Variable', 'DM Serif Display', 'JetBrains Mono Variable' in App.css
5. Verify ThemeProvider wraps the app in main.tsx
</verification>

<success_criteria>
- `bun run build` passes with zero errors
- Verlet OKLCH theme tokens present in App.css for both light and dark modes
- ThemeProvider wraps App with localStorage persistence (key: "teleop-station-theme")
- ModeToggle renders in App.tsx using shadcn components
- All three Verlet fonts (@fontsource packages) imported in CSS
- No daisyUI remnants in source code
- Window configured as 1280x800 with CSP in tauri.conf.json
- Path alias "@" resolves to "./src" in both Vite and TypeScript
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-01-SUMMARY.md`
</output>
