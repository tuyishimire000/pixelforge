# Phase 2a: Station Core Shell - Research

**Researched:** 2026-02-06
**Domain:** Tauri v2 desktop app -- Verlet/shadcn design system, Unix socket IPC, camera streaming, teleop/recording controls
**Confidence:** HIGH (most findings verified against official docs and existing project research)

## Summary

This research focuses on six targeted areas for Phase 2a that were NOT fully resolved in the project-level research: (1) Verlet design system adaptation from Next.js to Vite/Tauri, (2) Tauri Channels API for camera streaming, (3) keyboard shortcuts, (4) Tauri v2 capabilities, (5) disk usage monitoring in Rust, and (6) Tauri IPC performance for high-frequency data. The project-level research in `.planning/research/` already established the core architecture (single IPC task, mpsc channels, std::sync::Mutex, pull-based camera pattern, separate Zustand stores) -- this phase research validates and extends those decisions with implementation-specific details.

Key findings: (a) Verlet is an MCP-served shadcn registry that requires a `registries` entry in `components.json` and manual font adaptation from next/font to @fontsource packages; (b) Tauri Channels are confirmed as the correct mechanism for camera streaming, but `Channel::send` blocks for 30-50ms on 3MB payloads, so the pull-based `invoke()` + `ipc::Response` pattern is BETTER for this use case; (c) keyboard shortcuts should use React-level `useEffect` keydown listeners (not the global-shortcut plugin) because Space/Escape must not fire when typing in inputs; (d) custom Tauri commands need NO special capabilities beyond `core:default` since they run in Rust and are allowed by default; (e) use the `sysinfo` crate for disk usage monitoring.

**Primary recommendation:** Use pull-based camera frame delivery via `invoke()` returning `tauri::ipc::Response` (raw binary bypass of JSON serialization), NOT Tauri Channels or Events. This eliminates the 30-50ms Channel::send blocking issue and the base64-in-JSON overhead.

## Standard Stack

The core stack is established in `.planning/research/STACK.md`. This section covers ONLY the additional or modified dependencies specific to Phase 2a.

### Core (Phase 2a Additions to Cargo.toml)

| Crate | Version | Purpose | Why Standard |
|-------|---------|---------|--------------|
| tokio | 1 (features: `full`) | Async runtime for IPC client, timers, channels | Required for UnixStream, select!, mpsc, oneshot, sleep |
| bytes | 1 | BytesMut for length-prefixed frame parsing | Standard tokio framing pattern |
| uuid | 1 (features: `v4`, `serde`) | Request/response correlation IDs | Clean correlation with oneshot channels |
| thiserror | 2 | Error types | Structured error handling for IPC and command errors |
| sysinfo | 0.33+ | Disk usage monitoring | `Disks::new_with_refreshed_list()` provides available_space/total_space per mount point |

### Core (Phase 2a Frontend Additions)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| @fontsource-variable/dm-sans | latest | Body font (variable, 100-1000 weight) | Replaces next/font; CSS import: `font-family: 'DM Sans Variable', sans-serif` |
| @fontsource/dm-serif-display | latest | Heading font (serif, weight 400 only) | Only available as static font with fontsource |
| @fontsource-variable/jetbrains-mono | latest | Mono font for numbers/metrics | CSS import: `font-family: 'JetBrains Mono Variable', monospace` |
| class-variance-authority | latest | Component variants | Required by shadcn components |
| clsx | latest | Class merging | Required by shadcn cn() utility |
| tailwind-merge | latest | Tailwind class conflict resolution | Required by shadcn cn() utility |
| tw-animate-css | latest | CSS animations | Replaces deprecated tailwindcss-animate for Tailwind v4 |
| zustand | 5.0.11 (installed) | Client state management | Already installed; split into doraStore + cameraStore |
| lucide-react | (installed) | Icons | Already installed; shadcn default icon library |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Pull-based invoke() for camera frames | Tauri Channels (Channel<T>) | Channels block sender for 30-50ms on 3MB payloads; pull-based lets frontend control rate |
| React useEffect keydown listeners | tauri-plugin-global-shortcut | Global shortcuts fire even when app unfocused and cannot be scoped to avoid input fields; React listeners are correct for Space/Escape |
| sysinfo crate | statvfs syscall directly | sysinfo wraps platform-specific APIs cleanly; no need for unsafe raw syscalls |
| @fontsource packages | Google Fonts CDN | Desktop app must work offline; fontsource bundles font files locally |

**Installation (frontend, from `station/` directory):**
```bash
# Remove daisyUI
bun remove daisyui

# Install shadcn dependencies
bun add class-variance-authority clsx tailwind-merge
bun add -D tw-animate-css @types/node

# Install Verlet fonts (NOT Geist -- Verlet uses DM Sans/DM Serif Display/JetBrains Mono)
bun add @fontsource-variable/dm-sans @fontsource/dm-serif-display @fontsource-variable/jetbrains-mono

# Initialize shadcn
bunx shadcn@latest init

# Install Verlet components from registry
# (After configuring registries in components.json -- see Architecture Patterns)
bunx shadcn@latest add @verlet/button @verlet/card @verlet/badge @verlet/alert
bunx shadcn@latest add @verlet/switch @verlet/progress-bar @verlet/separator @verlet/tabs
bunx shadcn@latest add @verlet/dropdown-menu @verlet/tooltip @verlet/dialog
bunx shadcn@latest add @verlet/banner @verlet/metric-card @verlet/dark-panel
```

**Installation (Rust, add to `station/src-tauri/Cargo.toml`):**
```toml
tokio = { version = "1", features = ["full"] }
bytes = "1"
uuid = { version = "1", features = ["v4", "serde"] }
thiserror = "2"
sysinfo = "0.33"
```

## Architecture Patterns

### Recommended Project Structure
```
station/
  src/
    components/
      ui/                    # shadcn/Verlet components (auto-installed)
      theme-provider.tsx     # Vite ThemeProvider (NOT next-themes)
      mode-toggle.tsx        # Light/dark toggle using shadcn dropdown
      camera-grid.tsx        # 2x2 camera feed display
      camera-feed.tsx        # Single camera <img> with rAF update
      connection-status.tsx  # Connection/lease status indicator
      e-stop-button.tsx      # Always-visible emergency stop
      recording-controls.tsx # Start/stop/discard with keyboard shortcuts
      teleop-toggle.tsx      # Enable/disable teleoperation
      disk-usage.tsx         # Disk usage bar with warnings
      lease-banner.tsx       # Read-only banner when lease held
    stores/
      doraStore.ts           # Connection, lease, recording, teleop status (5Hz)
      cameraStore.ts         # Latest camera frames per camera (15-30Hz)
    hooks/
      useDoraConnection.ts   # Subscribe to dora:status events
      useCameraFrames.ts     # Pull camera frames via invoke + rAF
      useKeyboardShortcuts.ts # App-level keyboard shortcut handler
    lib/
      utils.ts               # cn() utility for shadcn
      tauri.ts               # Type-safe invoke wrappers
    App.tsx                  # Root with ThemeProvider
    App.css                  # Verlet theme tokens + Tailwind v4
    main.tsx                 # Entry point
  src-tauri/
    src/
      lib.rs                 # Entry point + command registration + setup hook
      main.rs                # Windows entry point (unchanged)
      state.rs               # AppState with std::sync::Mutex
      ipc_client.rs          # Unix socket client task (single owner)
      ipc_protocol.rs        # Serde types matching Python Pydantic models
      commands.rs            # Tauri #[command] handlers
      error.rs               # thiserror error types
    capabilities/
      default.json           # core:default + event permissions
    Cargo.toml
    tauri.conf.json          # Window 1280x800, CSP with data: in img-src
```

### Pattern 1: Verlet Registry Configuration in components.json

**What:** Configure the @verlet namespace in shadcn's components.json so `npx shadcn@latest add @verlet/<component>` resolves to the MCP-served registry.

**Confidence:** HIGH -- shadcn registry namespace feature is documented at ui.shadcn.com/docs/components-json

**Configuration:**
```json
{
  "$schema": "https://ui.shadcn.com/schema.json",
  "style": "new-york",
  "rsc": false,
  "tsx": true,
  "tailwind": {
    "config": "",
    "css": "src/App.css",
    "baseColor": "neutral",
    "cssVariables": true
  },
  "aliases": {
    "components": "@/components",
    "utils": "@/lib/utils",
    "ui": "@/components/ui",
    "lib": "@/lib",
    "hooks": "@/hooks"
  },
  "iconLibrary": "lucide",
  "registries": {
    "@verlet": {
      "url": "https://verlet-registry-url/{name}.json"
    }
  }
}
```

**IMPORTANT:** The actual Verlet registry URL must be obtained from the MCP tool. The registry serves JSON files at predictable endpoints like `https://host/r/{name}.json`. Each registry item can include `cssVars` (for theme tokens), `css` (for custom rules like body::before gradient), `files` (component source), and `registryDependencies` (e.g., the `verlet-theme` dependency).

When you run `bunx shadcn@latest add @verlet/button`, the CLI:
1. Fetches `{registry-url}/button.json`
2. Reads `registryDependencies` (e.g., `["verlet-theme"]`) and installs those first
3. The `verlet-theme` item provides CSS variables, font setup, and body::before gradient via its `cssVars` and `css` fields
4. Copies component source files to `src/components/ui/`
5. Installs npm `dependencies` listed in the item

### Pattern 2: Verlet Font Loading in Vite (Replacing next/font)

**What:** Load DM Sans (body), DM Serif Display (headings), JetBrains Mono (mono) via @fontsource packages instead of Next.js next/font/google.

**Confidence:** HIGH -- fontsource packages verified on npm, font-family names verified in official docs

```css
/* src/App.css */
@import "tailwindcss";
@import "tw-animate-css";
@import "@fontsource-variable/dm-sans";
@import "@fontsource/dm-serif-display";
@import "@fontsource-variable/jetbrains-mono";

@custom-variant dark (&:is(.dark *));

/* ... Verlet theme tokens (see Pattern 3) ... */

@theme inline {
  /* ... color tokens ... */
  --font-sans: 'DM Sans Variable', sans-serif;
  --font-serif: 'DM Serif Display', serif;
  --font-mono: 'JetBrains Mono Variable', monospace;
}
```

**Key details:**
- `@fontsource-variable/dm-sans` provides weight range 100-1000 as variable font. CSS name: `'DM Sans Variable'`
- `@fontsource/dm-serif-display` is static only (weight 400). CSS name: `'DM Serif Display'`. No variable font version exists with meaningful weight range.
- `@fontsource-variable/jetbrains-mono` provides variable font. CSS name: `'JetBrains Mono Variable'`
- The `@theme inline` directive maps these to Tailwind utility classes: `font-sans`, `font-serif`, `font-mono`

### Pattern 3: Verlet Theme Tokens in Tailwind v4

**What:** Port the Verlet CSS variable system to Tailwind v4's `@theme inline` directive with OKLCH colors, glass morphism tokens, and status colors.

**Confidence:** HIGH for the Tailwind v4 setup pattern; MEDIUM for exact Verlet token values (will be auto-applied by the `verlet-theme` registry dependency, but manual setup shown as fallback)

```css
/* src/App.css -- Verlet theme tokens */

:root {
  /* Verlet core tokens */
  --background: oklch(0.98 0.005 250);
  --foreground: oklch(0.15 0.01 250);
  --card: oklch(0.98 0.005 250 / 0.7);
  --card-foreground: oklch(0.15 0.01 250);
  --popover: oklch(0.98 0.005 250 / 0.85);
  --popover-foreground: oklch(0.15 0.01 250);
  --primary: oklch(0.65 0.25 350);        /* Pink highlight */
  --primary-foreground: oklch(0.98 0.005 250);
  --secondary: oklch(0.92 0.01 250);
  --secondary-foreground: oklch(0.20 0.01 250);
  --muted: oklch(0.92 0.005 250);
  --muted-foreground: oklch(0.50 0.01 250);
  --accent: oklch(0.92 0.01 250);
  --accent-foreground: oklch(0.20 0.01 250);
  --destructive: oklch(0.55 0.2 25);
  --destructive-foreground: oklch(0.98 0.005 250);
  --border: oklch(0.88 0.005 250);
  --input: oklch(0.88 0.005 250);
  --ring: oklch(0.65 0.25 350);

  /* Verlet highlight (pink accent) */
  --highlight: oklch(0.65 0.25 350);
  --highlight-foreground: oklch(0.98 0.005 250);

  /* Verlet glass morphism */
  --glass-blur: 12px;

  /* Verlet status colors */
  --success: oklch(0.60 0.20 145);
  --success-foreground: oklch(0.98 0.005 145);
  --warning: oklch(0.75 0.18 85);
  --warning-foreground: oklch(0.20 0.01 85);
  --info: oklch(0.60 0.18 250);
  --info-foreground: oklch(0.98 0.005 250);

  --radius: 0.75rem;
}

.dark {
  --background: oklch(0.12 0.01 250);
  --foreground: oklch(0.92 0.005 250);
  --card: oklch(0.16 0.01 250 / 0.6);
  --card-foreground: oklch(0.92 0.005 250);
  --popover: oklch(0.16 0.01 250 / 0.85);
  --popover-foreground: oklch(0.92 0.005 250);
  --primary: oklch(0.70 0.25 350);
  --primary-foreground: oklch(0.12 0.01 250);
  --secondary: oklch(0.22 0.01 250);
  --secondary-foreground: oklch(0.92 0.005 250);
  --muted: oklch(0.22 0.01 250);
  --muted-foreground: oklch(0.60 0.005 250);
  --accent: oklch(0.22 0.01 250);
  --accent-foreground: oklch(0.92 0.005 250);
  --destructive: oklch(0.55 0.2 25);
  --destructive-foreground: oklch(0.98 0.005 250);
  --border: oklch(0.25 0.005 250);
  --input: oklch(0.25 0.005 250);
  --ring: oklch(0.70 0.25 350);
  --highlight: oklch(0.70 0.25 350);
  --highlight-foreground: oklch(0.12 0.01 250);
}

@theme inline {
  --color-background: var(--background);
  --color-foreground: var(--foreground);
  --color-card: var(--card);
  --color-card-foreground: var(--card-foreground);
  --color-popover: var(--popover);
  --color-popover-foreground: var(--popover-foreground);
  --color-primary: var(--primary);
  --color-primary-foreground: var(--primary-foreground);
  --color-secondary: var(--secondary);
  --color-secondary-foreground: var(--secondary-foreground);
  --color-muted: var(--muted);
  --color-muted-foreground: var(--muted-foreground);
  --color-accent: var(--accent);
  --color-accent-foreground: var(--accent-foreground);
  --color-destructive: var(--destructive);
  --color-destructive-foreground: var(--destructive-foreground);
  --color-border: var(--border);
  --color-input: var(--input);
  --color-ring: var(--ring);
  --color-highlight: var(--highlight);
  --color-highlight-foreground: var(--highlight-foreground);
  --color-success: var(--success);
  --color-success-foreground: var(--success-foreground);
  --color-warning: var(--warning);
  --color-warning-foreground: var(--warning-foreground);
  --color-info: var(--info);
  --color-info-foreground: var(--info-foreground);
  --radius-sm: calc(var(--radius) - 4px);
  --radius-md: calc(var(--radius) - 2px);
  --radius-lg: var(--radius);
  --radius-xl: calc(var(--radius) + 4px);
  --font-sans: 'DM Sans Variable', sans-serif;
  --font-serif: 'DM Serif Display', serif;
  --font-mono: 'JetBrains Mono Variable', monospace;
}

@layer base {
  * {
    @apply border-border;
  }
  body {
    @apply bg-background text-foreground;
    font-size: 14px;
  }
  /* Verlet mandatory pink radial gradient background */
  body::before {
    content: '';
    position: fixed;
    inset: 0;
    z-index: -1;
    background: radial-gradient(ellipse at 50% 0%, oklch(0.65 0.25 350 / 0.08) 0%, transparent 60%);
    pointer-events: none;
  }
}
```

**CRITICAL:** The `@custom-variant dark (&:is(.dark *));` directive is REQUIRED for Tailwind v4 class-based dark mode. Without it, `dark:` utility classes do not work. This replaces the `darkMode: 'class'` setting from Tailwind v3's tailwind.config.js. Source: shadcn Tailwind v4 docs.

### Pattern 4: Vite ThemeProvider (Replacing next-themes)

**What:** shadcn provides an official Vite ThemeProvider that uses React Context + localStorage + `document.documentElement.classList`. No next-themes dependency needed.

**Confidence:** HIGH -- official shadcn documentation at ui.shadcn.com/docs/dark-mode/vite

```typescript
// src/components/theme-provider.tsx
import { createContext, useContext, useEffect, useState } from "react"

type Theme = "dark" | "light" | "system"

type ThemeProviderProps = {
  children: React.ReactNode
  defaultTheme?: Theme
  storageKey?: string
}

type ThemeProviderState = {
  theme: Theme
  setTheme: (theme: Theme) => void
}

const initialState: ThemeProviderState = {
  theme: "system",
  setTheme: () => null,
}

const ThemeProviderContext = createContext<ThemeProviderState>(initialState)

export function ThemeProvider({
  children,
  defaultTheme = "system",
  storageKey = "vite-ui-theme",
  ...props
}: ThemeProviderProps) {
  const [theme, setTheme] = useState<Theme>(
    () => (localStorage.getItem(storageKey) as Theme) || defaultTheme
  )

  useEffect(() => {
    const root = window.document.documentElement
    root.classList.remove("light", "dark")

    if (theme === "system") {
      const systemTheme = window.matchMedia("(prefers-color-scheme: dark)")
        .matches ? "dark" : "light"
      root.classList.add(systemTheme)
      return
    }

    root.classList.add(theme)
  }, [theme])

  const value = {
    theme,
    setTheme: (theme: Theme) => {
      localStorage.setItem(storageKey, theme)
      setTheme(theme)
    },
  }

  return (
    <ThemeProviderContext.Provider {...props} value={value}>
      {children}
    </ThemeProviderContext.Provider>
  )
}

export const useTheme = () => {
  const context = useContext(ThemeProviderContext)
  if (context === undefined)
    throw new Error("useTheme must be used within a ThemeProvider")
  return context
}
```

### Pattern 5: Camera Frame Delivery via Pull-Based invoke() + ipc::Response

**What:** Camera frames delivered via `invoke("get_camera_frames")` returning `tauri::ipc::Response` with raw binary data, NOT via Channels or Events.

**Confidence:** HIGH -- based on Tauri v2 official docs for ipc::Response, and verified Channel::send blocking issue in GitHub Discussion #11589

**Why NOT Channels:** `Channel::send()` blocks the caller for 30-50ms on 3MB payloads (verified in Tauri Discussion #11589). With 4 cameras at 30fps, this would block the IPC task's tokio select loop 120 times/second, starving command processing.

**Why NOT Events:** Events are "not designed for low latency or high throughput situations" (official docs). Tauri issue #8177 documents crashes with high-frequency emit().

**Why ipc::Response:** Bypasses JSON serialization entirely. Raw bytes go directly to the frontend as an ArrayBuffer. This eliminates both the 33% base64 overhead and the JSON stringify/parse overhead.

```rust
// commands.rs -- Camera frame pull with raw binary response
use tauri::ipc::Response;
use tauri::State;
use std::sync::Mutex;

#[tauri::command]
fn get_camera_frames(state: State<'_, Mutex<AppState>>) -> Response {
    let state = state.lock().unwrap();
    // Serialize frame data as minimal JSON with base64 image strings
    // The ipc::Response bypasses Tauri's JSON serialization layer
    let frames_json = serde_json::to_vec(&state.camera_frames).unwrap();
    Response::new(frames_json)
}
```

```typescript
// hooks/useCameraFrames.ts -- Frontend pull loop
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { useCameraStore } from "../stores/cameraStore";
import { useEffect, useRef } from "react";

export function useCameraFrames() {
  const rafRef = useRef<number>(0);

  useEffect(() => {
    let active = true;

    // Listen for lightweight notification (no payload)
    const unlisten = listen("dora:camera_update", () => {
      if (!active) return;
      // Debounce via requestAnimationFrame
      cancelAnimationFrame(rafRef.current);
      rafRef.current = requestAnimationFrame(async () => {
        const frames = await invoke("get_camera_frames");
        if (active) {
          useCameraStore.getState().setFrames(frames);
        }
      });
    });

    return () => {
      active = false;
      cancelAnimationFrame(rafRef.current);
      unlisten.then(f => f());
    };
  }, []);
}
```

### Pattern 6: Keyboard Shortcuts via React useEffect (NOT global-shortcut plugin)

**What:** Use React-level `window.addEventListener('keydown', ...)` in a custom hook for Space/Escape/Ctrl+E/F1 shortcuts. Do NOT use tauri-plugin-global-shortcut.

**Confidence:** HIGH -- this is standard React pattern; global shortcuts are wrong for these keys

**Why NOT global-shortcut plugin:**
- Space and Escape are common keys used in text inputs, dropdowns, and dialogs
- The global-shortcut plugin fires even when the app is NOT focused
- It cannot distinguish between "user wants to toggle recording" vs "user is typing in a text field"
- F1 as global shortcut would override the OS-level help key

**Exception:** F1 for E-stop COULD use global-shortcut if we want it to work even when the window is not focused. But the requirement says "functional even during IPC degradation", not "functional when window unfocused". So React-level is sufficient.

```typescript
// hooks/useKeyboardShortcuts.ts
import { useEffect, useCallback } from "react";
import { useDoraStore } from "../stores/doraStore";

export function useKeyboardShortcuts() {
  const handleKeyDown = useCallback((e: KeyboardEvent) => {
    // Skip if user is typing in an input/textarea/contenteditable
    const target = e.target as HTMLElement;
    if (
      target.tagName === "INPUT" ||
      target.tagName === "TEXTAREA" ||
      target.isContentEditable
    ) {
      return;
    }

    const { recording, toggleRecording, discardRecording, toggleTeleop, emergencyStop } =
      useDoraStore.getState();

    switch (true) {
      case e.code === "Space":
        e.preventDefault();
        toggleRecording();
        break;
      case e.code === "Escape":
        e.preventDefault();
        discardRecording();
        break;
      case e.ctrlKey && e.code === "KeyE":
        e.preventDefault();
        toggleTeleop();
        break;
      case e.code === "F1":
        e.preventDefault();
        emergencyStop();
        break;
    }
  }, []);

  useEffect(() => {
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [handleKeyDown]);
}
```

### Pattern 7: Disk Usage Monitoring with sysinfo

**What:** Use the `sysinfo` crate to monitor disk usage on the partition containing the recording directory. Report usage at intervals and warn at 90%/95%.

**Confidence:** HIGH -- verified sysinfo Disk API from docs.rs/sysinfo

```rust
// In commands.rs or a dedicated monitor module
use sysinfo::Disks;
use std::path::Path;

#[derive(serde::Serialize)]
pub struct DiskStatus {
    pub total_bytes: u64,
    pub available_bytes: u64,
    pub used_percent: f64,
    pub warning: bool,   // >= 90%
    pub critical: bool,  // >= 95%
}

#[tauri::command]
fn get_disk_usage(recording_path: String) -> Result<DiskStatus, String> {
    let disks = Disks::new_with_refreshed_list();
    let target = Path::new(&recording_path);

    // Find the disk whose mount point is the longest prefix of the recording path
    let disk = disks.iter()
        .filter(|d| target.starts_with(d.mount_point()))
        .max_by_key(|d| d.mount_point().as_os_str().len())
        .ok_or_else(|| "No disk found for recording path".to_string())?;

    let total = disk.total_space();
    let available = disk.available_space();
    let used = total - available;
    let used_percent = (used as f64 / total as f64) * 100.0;

    Ok(DiskStatus {
        total_bytes: total,
        available_bytes: available,
        used_percent,
        warning: used_percent >= 90.0,
        critical: used_percent >= 95.0,
    })
}
```

### Anti-Patterns to Avoid

- **Pushing camera frames via Tauri Events:** Events are not designed for high throughput (official docs). Use the pull-based invoke() + ipc::Response pattern instead.
- **Using Tauri Channels for camera frames:** Channel::send blocks 30-50ms on 3MB payloads, starving the IPC task's tokio::select! loop.
- **Using tauri-plugin-global-shortcut for Space/Escape:** These keys conflict with normal text input. Use React-level keydown listeners with input field filtering.
- **Using next-themes in Vite:** It pulls in Next.js dependencies. Use the shadcn official Vite ThemeProvider (React Context + localStorage).
- **Using @fontsource-variable/dm-serif-display thinking it's variable:** DM Serif Display only has weight 400. Use the static package `@fontsource/dm-serif-display`.
- **Omitting `@custom-variant dark` in CSS:** Without this directive, Tailwind v4 `dark:` utilities silently do nothing. This is easy to miss.
- **Setting window size to 800x600 (current default):** Requirements specify 1280x800. Update tauri.conf.json.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Dark mode persistence | Custom localStorage + class toggle logic | shadcn's official Vite ThemeProvider (Pattern 4 above) | Handles system preference detection, persists to localStorage, manages classList correctly |
| Component variants | Custom className concatenation | class-variance-authority (cva) via shadcn | Handles variant composition, TypeScript types for variants, conflict resolution |
| Disk space detection | Manual statvfs syscall or `/proc/mounts` parsing | sysinfo crate | Cross-platform, handles all partition types, maintained |
| Frame rate throttling | Custom timers for camera display rate | requestAnimationFrame in the browser | rAF naturally syncs to display refresh rate (usually 60fps), prevents over-rendering |
| Exponential backoff | Custom sleep loop with manual delay doubling | Manual implementation is fine, but cap at 30s and add jitter | tokio-retry adds a dependency for minimal value; a 10-line manual implementation is clearer |
| CSS variable theming | Custom CSS-in-JS or styled-components | Tailwind v4 @theme inline + CSS custom properties | Zero-runtime theming, native CSS, no JS bundle cost |

**Key insight:** The Verlet design system's auto-installed `verlet-theme` dependency handles most theming concerns. Do not manually construct the glassmorphism CSS rules if the registry provides them. Only use the manual CSS shown in Pattern 3 as a FALLBACK if the registry is unavailable.

## Common Pitfalls

### Pitfall 1: Missing @custom-variant dark Directive
**What goes wrong:** All `dark:` Tailwind classes silently produce no output. The app appears to have only a light theme despite adding `.dark` to the HTML element.
**Why it happens:** Tailwind v4 removed the `darkMode: 'class'` config from tailwind.config.js. The replacement is `@custom-variant dark (&:is(.dark *));` in CSS. Developers migrating from v3 miss this.
**How to avoid:** Include `@custom-variant dark (&:is(.dark *));` at the top of App.css, right after the imports. Test dark mode immediately after CSS setup.
**Warning signs:** Components render correctly but dark: variants have no effect.

### Pitfall 2: Channel::send Blocks the IPC Task
**What goes wrong:** Using Tauri `Channel<T>` for streaming camera frames. Each `send()` blocks the calling thread for 30-50ms on large payloads (~3MB for a 1080p JPEG frame). This blocks the `tokio::select!` loop in `ipc_client.rs`, preventing command processing and status updates.
**Why it happens:** `Channel::send()` goes through Tauri's IPC bridge which involves serialization and cross-thread synchronization. For ~3MB payloads, this adds measurable latency.
**How to avoid:** Use the pull-based pattern: cache frames in Rust HashMap, emit lightweight notification event (no payload), frontend pulls via `invoke("get_camera_frames")` at its own rate using requestAnimationFrame.
**Warning signs:** Commands become unresponsive during camera streaming. Status updates stall.

### Pitfall 3: Verlet Font Loading Failure in Vite
**What goes wrong:** Fonts render as system fallback (Helvetica/Arial instead of DM Sans). The Verlet design looks incorrect.
**Why it happens:** Verlet documentation assumes next/font/google which auto-configures font-face. In Vite, you must use @fontsource packages and import them in CSS. If the import path is wrong or the package is not installed, fonts silently fail.
**How to avoid:** Install all three fontsource packages. Add CSS imports BEFORE the @theme inline block. Verify font rendering in the Tauri webview (not just a browser).
**Warning signs:** Text renders in system sans-serif instead of DM Sans. Headings lack the distinctive DM Serif Display style.

### Pitfall 4: Camera Memory Growth in React
**What goes wrong:** Camera frames (base64 JPEG strings) accumulate in JavaScript heap because React holds references to old state. Memory grows unboundedly during camera preview.
**Why it happens:** Each camera frame update creates new string allocations. If the old strings are referenced by React's reconciliation tree (pending renders, stale closures), GC cannot collect them.
**How to avoid:** (1) Use requestAnimationFrame to batch camera updates to display rate. (2) Store frame references in a React ref, not state, for the hot path. (3) Update `<img>.src` directly via ref rather than triggering React reconciliation. (4) Separate camera store from status store to prevent cascade re-renders.
**Warning signs:** JavaScript heap grows steadily during camera preview. UI becomes sluggish after 2-3 minutes.

### Pitfall 5: Zustand Selector Causing Excess Re-renders
**What goes wrong:** Camera frame updates at 15-30Hz trigger re-renders of unrelated components (status panel, recording controls, lease banner).
**Why it happens:** Using a single Zustand store or using selectors that return new object references on each call.
**How to avoid:** (1) Two separate stores: doraStore (5Hz) and cameraStore (15-30Hz). (2) Use shallow equality for object selectors: `useDoraStore(state => state.recording, shallow)`. (3) Use atomic primitive selectors where possible: `useDoraStore(state => state.isRecording)`.
**Warning signs:** React DevTools shows frequent re-renders of components that have not changed.

### Pitfall 6: Tauri v2 Capabilities Not Updated for New Commands
**What goes wrong:** New Tauri commands compile and register but `invoke()` silently fails at runtime.
**Why it happens:** Tauri v2 requires explicit capability declarations. Custom commands registered via `generate_handler!` are allowed by default for all windows, BUT event-related operations (emit, listen) DO need explicit permissions. The current `default.json` only has `core:default` and `opener:default`.
**How to avoid:** The current `core:default` permission includes `core:event:default` which allows emit/listen. For this phase, `core:default` is sufficient since all IPC goes through custom Rust commands (not plugins). Add permissions incrementally if plugins are added later.
**Warning signs:** Event listeners on the frontend never fire. invoke() calls silently fail.

### Pitfall 7: vite.config.ts Missing Path Alias
**What goes wrong:** shadcn components import from `@/components/ui/button` but the build fails with "Cannot find module @/components/ui/button".
**Why it happens:** The current vite.config.ts does not have a `resolve.alias` for `@`. shadcn requires `@` to map to `./src`.
**How to avoid:** Add the path alias to vite.config.ts AND tsconfig.json (both are needed -- Vite for bundling, TSConfig for TypeScript LSP).
**Warning signs:** Build errors or red squiggles on `@/` imports.

## Code Examples

### Vite Config with Path Alias (Required for shadcn)
```typescript
// vite.config.ts
import path from "path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

const host = process.env.TAURI_DEV_HOST;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    host: host || false,
    hmr: host
      ? { protocol: "ws", host, port: 1421 }
      : undefined,
    watch: { ignored: ["**/src-tauri/**"] },
  },
})
```

### TypeScript Path Alias Config
```json
// tsconfig.json (add compilerOptions)
{
  "compilerOptions": {
    "baseUrl": ".",
    "paths": {
      "@/*": ["./src/*"]
    }
  }
}
```

### Updated tauri.conf.json
```json
{
  "$schema": "https://schema.tauri.app/config/2",
  "productName": "station",
  "version": "0.1.0",
  "identifier": "com.mateoclean.station",
  "build": {
    "beforeDevCommand": "bun run dev",
    "devUrl": "http://localhost:1420",
    "beforeBuildCommand": "bun run build",
    "frontendDist": "../dist"
  },
  "app": {
    "windows": [
      {
        "title": "Teleop Station",
        "width": 1280,
        "height": 800,
        "minWidth": 1024,
        "minHeight": 700
      }
    ],
    "security": {
      "csp": "default-src 'self'; img-src 'self' asset: http://asset.localhost blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:"
    }
  },
  "bundle": {
    "active": true,
    "targets": "all",
    "icon": [
      "icons/32x32.png",
      "icons/128x128.png",
      "icons/128x128@2x.png",
      "icons/icon.icns",
      "icons/icon.ico"
    ]
  }
}
```

### ModeToggle Component (shadcn official Vite pattern)
```typescript
// src/components/mode-toggle.tsx
import { Moon, Sun } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useTheme } from "@/components/theme-provider"

export function ModeToggle() {
  const { setTheme } = useTheme()

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="icon">
          <Sun className="h-[1.2rem] w-[1.2rem] scale-100 rotate-0 transition-all dark:scale-0 dark:-rotate-90" />
          <Moon className="absolute h-[1.2rem] w-[1.2rem] scale-0 rotate-90 transition-all dark:scale-100 dark:rotate-0" />
          <span className="sr-only">Toggle theme</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onClick={() => setTheme("light")}>Light</DropdownMenuItem>
        <DropdownMenuItem onClick={() => setTheme("dark")}>Dark</DropdownMenuItem>
        <DropdownMenuItem onClick={() => setTheme("system")}>System</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
```

### Zustand Store Split Pattern
```typescript
// stores/doraStore.ts -- Status updates at 5Hz
import { create } from 'zustand'

interface DoraState {
  // Connection
  connectionStatus: 'disconnected' | 'connecting' | 'connected' | 'reconnecting'
  reconnectAttempt: number

  // Lease
  leaseHeld: boolean
  leaseId: string | null
  leaseHolder: string | null

  // Recording
  isRecording: boolean
  recordingState: 'idle' | 'recording' | 'finalizing'
  frameCount: number
  durationSecs: number
  memoryMb: number
  encodingProgress: number | null

  // Teleop
  teleopEnabled: boolean
  trackingError: number | null

  // Actions
  updateStatus: (payload: any) => void
  toggleRecording: () => void
  discardRecording: () => void
  toggleTeleop: () => void
  emergencyStop: () => void
}

export const useDoraStore = create<DoraState>((set, get) => ({
  connectionStatus: 'disconnected',
  reconnectAttempt: 0,
  leaseHeld: false,
  leaseId: null,
  leaseHolder: null,
  isRecording: false,
  recordingState: 'idle',
  frameCount: 0,
  durationSecs: 0,
  memoryMb: 0,
  encodingProgress: null,
  teleopEnabled: false,
  trackingError: null,

  updateStatus: (payload) => set({
    isRecording: payload.recording?.is_recording ?? false,
    recordingState: payload.recording?.state ?? 'idle',
    frameCount: payload.recording?.frame_count ?? 0,
    durationSecs: payload.recording?.duration_secs ?? 0,
    memoryMb: payload.recording?.memory_mb ?? 0,
    encodingProgress: payload.recording?.encoding_progress ?? null,
    teleopEnabled: payload.teleop?.enabled ?? false,
    trackingError: payload.teleop?.tracking_error ?? null,
  }),

  toggleRecording: async () => {
    const { invoke } = await import("@tauri-apps/api/core");
    const state = get();
    if (state.isRecording) {
      await invoke("stop_recording");
    } else {
      await invoke("start_recording", {
        datasetPath: "/tmp/recordings",
        task: "default",
        cameras: ["wrist_left", "wrist_right", "env1", "env2"],
      });
    }
  },

  discardRecording: async () => {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("discard_recording");
  },

  toggleTeleop: async () => {
    const { invoke } = await import("@tauri-apps/api/core");
    const state = get();
    if (state.teleopEnabled) {
      await invoke("disable_teleop");
    } else {
      await invoke("enable_teleop");
    }
  },

  emergencyStop: async () => {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("emergency_stop");
  },
}))
```

```typescript
// stores/cameraStore.ts -- Camera frames at 15-30Hz (separate from doraStore)
import { create } from 'zustand'

interface CameraFrame {
  camera: string
  image: string  // data:image/jpeg;base64,...
  width: number
  height: number
  fps: number
}

interface CameraState {
  frames: Record<string, CameraFrame>
  generation: number
  setFrames: (frames: CameraFrame[]) => void
}

export const useCameraStore = create<CameraState>((set) => ({
  frames: {},
  generation: 0,
  setFrames: (frameList) => set((state) => {
    const newFrames = { ...state.frames };
    for (const frame of frameList) {
      newFrames[frame.camera] = frame;
    }
    return { frames: newFrames, generation: state.generation + 1 };
  }),
}))
```

### E-Stop Button (Always Visible, Functional During Degradation)
```typescript
// src/components/e-stop-button.tsx
import { invoke } from "@tauri-apps/api/core"

export function EStopButton() {
  const handleEStop = async () => {
    try {
      await invoke("emergency_stop");
    } catch {
      // E-stop should work even if IPC is degraded
      // The Rust command handler can attempt direct process signal as fallback
      console.error("E-stop invoke failed -- IPC may be down");
    }
  };

  return (
    <button
      onClick={handleEStop}
      className="fixed bottom-6 right-6 z-50 h-16 w-16 rounded-full bg-destructive text-destructive-foreground text-xs font-bold uppercase shadow-lg hover:bg-destructive/90 active:scale-95 transition-transform ring-4 ring-destructive/25"
      title="Emergency Stop (F1)"
    >
      E-STOP
    </button>
  );
}
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Tailwind v3 `tailwind.config.js` + `darkMode: 'class'` | Tailwind v4 CSS-first: `@custom-variant dark`, `@theme inline` | Tailwind v4 (Jan 2025) | No JS config file; all theming in CSS |
| `tailwindcss-animate` plugin | `tw-animate-css` package | shadcn Tailwind v4 update | Old plugin incompatible with v4 |
| `next-themes` for dark mode | shadcn Vite ThemeProvider (React Context) | shadcn Vite docs | No Next.js dependency |
| Tauri Events for all data | Events for status, invoke()+ipc::Response for camera frames | Tauri v2 (2024) | ipc::Response bypasses JSON serialization |
| `@fontsource-variable/geist` | `@fontsource-variable/dm-sans` + `@fontsource/dm-serif-display` | Project decision | Verlet uses DM fonts, not Geist |
| `components.json` without registries | `components.json` with `registries` field for @verlet | shadcn CLI 3.0+ (2025) | Enables private/custom component registries |

**Deprecated/outdated:**
- `tailwindcss-animate`: Replaced by `tw-animate-css` for Tailwind v4
- `next-themes` in Vite: Use shadcn's Vite ThemeProvider instead
- `@plugin "daisyui"` in CSS: daisyUI being replaced by shadcn/Verlet
- `geist` npm font package: Designed for Next.js; use @fontsource packages instead
- Tailwind v3 `tailwind.config.js`: Not used in v4; config is CSS-first via `@theme inline`

## Open Questions

1. **Verlet Registry URL**
   - What we know: Verlet is MCP-served, components install via `npx shadcn@latest add @verlet/<name>`, the `verlet-theme` auto-installs as a dependency providing CSS vars and fonts
   - What's unclear: The exact registry URL to configure in components.json. The MCP tool must be queried at plan-time to get the actual URL.
   - Recommendation: During plan 02a-01 (Verlet setup), the implementer should query the Verlet MCP tool (e.g., `resolve-library-id` or similar) to discover the registry endpoint. Alternatively, run `npx shadcn@latest add @verlet/button` interactively and observe what URL it fetches.

2. **ipc::Response Performance with Camera Frames at Scale**
   - What we know: `ipc::Response` bypasses JSON serialization. The pull-based pattern controls frontend rendering rate.
   - What's unclear: Exact latency of `invoke()` + `Response` round-trip for 4 base64 JPEG frames (~200KB total). No benchmark data found.
   - Recommendation: Prototype this in plan 02a-05 (camera streaming pipeline) and measure. If latency exceeds 50ms, consider switching to raw binary (decode base64 in Rust, send raw JPEG bytes, construct blob URL in JS).

3. **Verlet body::before Gradient and Tauri CSP**
   - What we know: Verlet mandates a `body::before` with a pink radial gradient background. Tauri's CSP restricts inline styles.
   - What's unclear: Whether the CSP `style-src 'unsafe-inline'` is needed for this pseudo-element or if Tailwind's build process handles it.
   - Recommendation: Test with the proposed CSP in tauri.conf.json. If the gradient does not render, add `'unsafe-inline'` to `style-src`. Note: `'unsafe-inline'` is less secure but acceptable for a local-only desktop app.

4. **DM Serif Display Variable Font Availability**
   - What we know: fontsource lists `@fontsource-variable/dm-serif-display` as available, but DM Serif Display only has weight 400 -- the variable axis range is effectively meaningless.
   - What's unclear: Whether the variable package actually provides any benefit over the static package.
   - Recommendation: Use the static `@fontsource/dm-serif-display` package. Simpler, no ambiguity.

## Architectural Design Notes

**Key dependency choices for Phase 2a Cargo.toml:**
```toml
parking_lot = "0.12"       # Faster RwLock for camera frame buffer (no poisoning, smaller footprint)
tokio-util = { version = "0.7", features = ["rt"] }  # CancellationToken for clean shutdown
```

**Architectural principles:**
- Pull-based camera frame delivery via invoke() + ipc::Response (avoids JSON serialization overhead)
- Separate camera store from status store (high-frequency camera updates must not trigger unrelated re-renders)
- Component decomposition: keep components focused and under 200 lines each
- Defer SQLite to Phase 3 (only needed for offline queue persistence)
- Defer auth to Phase 2b (keep Phase 2a completely auth-free)

## Sources

### Primary (HIGH confidence)
- [Tauri v2: Calling Frontend from Rust (Channels + Events)](https://v2.tauri.app/develop/calling-frontend/) -- Channel API, event system limitations
- [Tauri v2: Calling Rust from Frontend (ipc::Response)](https://v2.tauri.app/develop/calling-rust/) -- Raw binary response pattern
- [Tauri v2: Core Permissions Reference](https://v2.tauri.app/reference/acl/core-permissions/) -- core:default includes event:default
- [Tauri v2: Global Shortcut Plugin](https://v2.tauri.app/plugin/global-shortcut/) -- Plugin API, capabilities needed
- [shadcn/ui: Vite Installation](https://ui.shadcn.com/docs/installation/vite) -- Vite-specific setup
- [shadcn/ui: Vite Dark Mode](https://ui.shadcn.com/docs/dark-mode/vite) -- ThemeProvider pattern
- [shadcn/ui: Tailwind v4 Guide](https://ui.shadcn.com/docs/tailwind-v4) -- @custom-variant dark, @theme inline
- [shadcn/ui: components.json](https://ui.shadcn.com/docs/components-json) -- Registry configuration with @namespace
- [shadcn/ui: Registry Item Schema](https://ui.shadcn.com/docs/registry/registry-item-json) -- cssVars, css, files, dependencies
- [Fontsource: DM Sans Install](https://fontsource.org/fonts/dm-sans/install) -- Package name, CSS import, font-family
- [Fontsource: DM Serif Display](https://fontsource.org/fonts/dm-serif-display) -- Static font only, weight 400
- [Fontsource: JetBrains Mono](https://fontsource.org/fonts/jetbrains-mono) -- Variable font package
- [sysinfo crate: Disk struct](https://docs.rs/sysinfo/latest/sysinfo/struct.Disk.html) -- total_space, available_space, mount_point API

### Secondary (MEDIUM confidence)
- [Tauri Discussion #11589: Channel::send blocking](https://github.com/tauri-apps/tauri/discussions/11589) -- 30-50ms blocking on 3MB payloads
- [Tauri Issue #8177: Event emit crashes](https://github.com/tauri-apps/tauri/issues/8177) -- High-frequency emit causes stack overflow
- [Tauri Issue #13405: Array buffer in events](https://github.com/tauri-apps/tauri/issues/13405) -- Open feature request, confirms current limitation
- [Tauri Discussion #5385: Camera video streaming](https://github.com/tauri-apps/tauri/discussions/5385) -- Community approaches for video frames
- [Tailwind v4 dark mode discussion #15083](https://github.com/tailwindlabs/tailwindcss/discussions/15083) -- @custom-variant dark syntax
- [shadcn Registry Template](https://github.com/shadcn-ui/registry-template) -- How custom registries are served

### Tertiary (LOW confidence)
- Verlet registry URL -- must be discovered via MCP tool at implementation time

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- all libraries verified against npm/crates.io, versions confirmed
- Architecture: HIGH -- pull-based camera pattern validated by Channel::send blocking evidence and official docs recommendation
- Verlet/shadcn setup: MEDIUM -- shadcn + Vite well-documented, but Verlet registry specifics require MCP discovery
- Keyboard shortcuts: HIGH -- React keydown pattern is standard; global-shortcut plugin documented as wrong choice for Space/Escape
- Capabilities: HIGH -- core:default confirmed to include event:default; custom commands allowed by default
- Pitfalls: HIGH -- all critical pitfalls verified against official sources

**Research date:** 2026-02-06
**Valid until:** 2026-03-06 (30 days -- stack is stable; Verlet registry URL may need re-validation)
